-- Preserve every existing prediction ID; old per-version rows remain archived snapshots.
DELETE FROM public.pipeline_runs p USING public.pipeline_runs newer
WHERE p.job_name=newer.job_name AND p.ran_at=newer.ran_at AND p.id<newer.id;
ALTER TABLE public.pipeline_runs ADD CONSTRAINT pipeline_runs_job_stamp_key UNIQUE(job_name,ran_at);

ALTER TABLE public.predictions DROP CONSTRAINT IF EXISTS predictions_match_id_version_key;
ALTER TABLE public.predictions ADD CONSTRAINT predictions_snapshot_key UNIQUE (match_id, version, created_at);

UPDATE public.predictions SET is_latest = false WHERE is_latest;
UPDATE public.predictions p SET is_latest = true
WHERE p.id IN (
  SELECT DISTINCT ON (p.match_id) p.id
  FROM public.predictions p JOIN public.matches m ON m.id = p.match_id
  WHERE p.created_at < m.kickoff_utc AND lower(p.model_source) !~ '(backfill|live|invalidated-fixture)'
    AND p.created_at >= coalesce((m.ext_ids->>'prediction_valid_after')::timestamptz,'0001-01-01'::timestamptz)
  ORDER BY p.match_id, p.created_at DESC, p.id DESC
);
CREATE UNIQUE INDEX predictions_one_latest ON public.predictions(match_id) WHERE is_latest;

CREATE FUNCTION public.sync_prediction_snapshot(prediction jsonb, factors jsonb)
RETURNS TABLE(id integer, match_id text, version text, created_at timestamptz)
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
  incoming public.predictions;
  stored public.predictions;
  normalized_factors jsonb;
  stored_factors jsonb;
  winner integer;
BEGIN
  IF jsonb_typeof(prediction) IS DISTINCT FROM 'object'
     OR jsonb_typeof(factors) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'snapshot object and factor array required';
  END IF;
  incoming := jsonb_populate_record(NULL::public.predictions, prediction);
  incoming.is_latest := false;
  incoming.model_source := coalesce(incoming.model_source, 'dixon-coles+nlp');
  incoming.top_scores := coalesce(incoming.top_scores, '[]'::jsonb);
  IF incoming.match_id IS NULL OR incoming.version IS NULL OR incoming.created_at IS NULL THEN
    RAISE EXCEPTION 'snapshot key required';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(incoming.match_id, 0));
  SELECT coalesce(jsonb_agg(f ORDER BY f::text), '[]'::jsonb) INTO normalized_factors
  FROM (
    SELECT to_jsonb(r) - 'id' - 'prediction_id' AS f
    FROM jsonb_populate_recordset(NULL::public.prediction_factors, factors) r
  ) s;
  SELECT p.* INTO stored FROM public.predictions p
  WHERE p.match_id = incoming.match_id AND p.version = incoming.version AND p.created_at = incoming.created_at;
  IF FOUND THEN
    SELECT coalesce(jsonb_agg(f ORDER BY f::text), '[]'::jsonb) INTO stored_factors
    FROM (SELECT to_jsonb(f) - 'id' - 'prediction_id' AS f
          FROM public.prediction_factors f WHERE f.prediction_id = stored.id) s;
    IF (to_jsonb(stored) - 'id' - 'is_latest') IS DISTINCT FROM (to_jsonb(incoming) - 'id' - 'is_latest')
       OR stored_factors IS DISTINCT FROM normalized_factors THEN
      RAISE EXCEPTION 'immutable snapshot content mismatch';
    END IF;
  ELSE
    INSERT INTO public.predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,
      top_scores,ko_prob_home,ko_prob_away,confidence,conclusion,model_source,is_latest,created_at)
    VALUES(incoming.match_id,incoming.version,incoming.p_home,incoming.p_draw,incoming.p_away,
      incoming.lambda_home,incoming.lambda_away,incoming.top_scores,incoming.ko_prob_home,incoming.ko_prob_away,
      incoming.confidence,incoming.conclusion,incoming.model_source,false,incoming.created_at)
    RETURNING * INTO stored;
    INSERT INTO public.prediction_factors(prediction_id,team,direction,category,summary,impact,
      delta_pct,source_name,source_url,source_date)
    SELECT stored.id,r.team,r.direction,r.category,r.summary,r.impact,r.delta_pct,r.source_name,r.source_url,r.source_date
    FROM jsonb_populate_recordset(NULL::public.prediction_factors, normalized_factors) r;
  END IF;
  SELECT p.id INTO winner FROM public.predictions p JOIN public.matches m ON m.id = p.match_id
  WHERE p.match_id = incoming.match_id AND p.created_at < m.kickoff_utc
    AND lower(p.model_source) !~ '(backfill|live|invalidated-fixture)'
    AND p.created_at >= coalesce((m.ext_ids->>'prediction_valid_after')::timestamptz,'0001-01-01'::timestamptz)
  ORDER BY p.created_at DESC,p.id DESC LIMIT 1;
  UPDATE public.predictions p SET is_latest = false WHERE p.match_id = incoming.match_id AND p.is_latest;
  UPDATE public.predictions p SET is_latest = true WHERE p.id = winner;
  RETURN QUERY SELECT stored.id,stored.match_id,stored.version,stored.created_at;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_prediction_snapshot(jsonb,jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sync_prediction_snapshot(jsonb,jsonb) TO service_role;

CREATE FUNCTION public.sync_scoped_rows(table_name text, tombstones jsonb, rows jsonb)
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
  keys text[];
  key text;
  item jsonb;
  predicate text;
  columns text;
  updates text;
  conflict_columns text;
BEGIN
  keys := CASE table_name
    WHEN 'team_form' THEN ARRAY['team_id','match_ref']
    WHEN 'head_to_head' THEN ARRAY['match_id','past_date','home_team','away_team']
    WHEN 'availability' THEN ARRAY['team_id','player_name']
    WHEN 'lineups' THEN ARRAY['match_id','team_id']
    WHEN 'standings' THEN ARRAY['competition_code','season','team_id']
    WHEN 'backtest_results' THEN ARRAY['competition_code','season']
    WHEN 'evaluations' THEN ARRAY['match_id']
    ELSE NULL END;
  IF keys IS NULL OR jsonb_typeof(tombstones) IS DISTINCT FROM 'array'
     OR jsonb_typeof(rows) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'unsupported sync scope';
  END IF;
  -- Serialize each mutable table, including delete+reinsert races from overlapping jobs.
  PERFORM pg_advisory_xact_lock(hashtextextended('sync_scoped_rows:' || table_name,0));
  FOR item IN SELECT value FROM jsonb_array_elements(tombstones) LOOP
    IF jsonb_typeof(item) IS DISTINCT FROM 'object'
       OR (SELECT count(*) FROM jsonb_object_keys(item)) <> cardinality(keys) THEN
      RAISE EXCEPTION 'invalid tombstone key';
    END IF;
    FOREACH key IN ARRAY keys LOOP
      IF item->>key IS NULL OR item->>key = '' THEN RAISE EXCEPTION 'missing tombstone key'; END IF;
    END LOOP;
  END LOOP;
  FOR item IN SELECT value FROM jsonb_array_elements(rows) LOOP
    IF jsonb_typeof(item) IS DISTINCT FROM 'object' OR item ? 'id' THEN
      RAISE EXCEPTION 'invalid scoped row';
    END IF;
    FOREACH key IN ARRAY keys LOOP
      IF item->>key IS NULL OR item->>key = '' THEN RAISE EXCEPTION 'missing row key'; END IF;
    END LOOP;
  END LOOP;
  SELECT string_agg(format('t.%I = d.%I',k,k),' AND '), string_agg(format('%I',k),',')
    INTO predicate, conflict_columns FROM unnest(keys) k;
  EXECUTE format('DELETE FROM public.%I t USING jsonb_populate_recordset(NULL::public.%I,$1) d WHERE %s',
    table_name,table_name,predicate) USING tombstones;
  SELECT string_agg(format('%I',a.attname),',' ORDER BY a.attnum),
         string_agg(format('%I = excluded.%I',a.attname,a.attname),',' ORDER BY a.attnum)
    FILTER (WHERE NOT a.attname = ANY(keys))
    INTO columns,updates
    FROM pg_attribute a WHERE a.attrelid = format('public.%I',table_name)::regclass
      AND a.attnum > 0 AND NOT a.attisdropped AND a.attname <> 'id';
  EXECUTE format('INSERT INTO public.%I(%s) SELECT %s FROM jsonb_populate_recordset(NULL::public.%I,$1) '
    || 'ON CONFLICT (%s) DO UPDATE SET %s',table_name,columns,columns,table_name,conflict_columns,updates) USING rows;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_scoped_rows(text,jsonb,jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sync_scoped_rows(text,jsonb,jsonb) TO service_role;

CREATE FUNCTION public.sync_schema_version() RETURNS integer
LANGUAGE sql SECURITY INVOKER SET search_path = '' AS $$ SELECT 1 $$;
REVOKE ALL ON FUNCTION public.sync_schema_version() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sync_schema_version() TO service_role;

DO $$
DECLARE tbl text; seq text;
BEGIN
  GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
  FOREACH tbl IN ARRAY ARRAY['competitions','teams','matches','standings','team_form','head_to_head',
    'availability','lineups','news','predictions','prediction_factors','evaluations','backtest_results','pipeline_runs']
  LOOP
    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM PUBLIC, anon, authenticated, service_role',tbl);
    EXECUTE format('GRANT SELECT ON TABLE public.%I TO anon, authenticated',tbl);
    EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON TABLE public.%I TO service_role',tbl);
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',tbl);
    seq := NULL;
    IF tbl <> 'evaluations' THEN
      seq := pg_get_serial_sequence('public.' || tbl,'id');
    END IF;
    IF seq IS NOT NULL THEN
      EXECUTE format('REVOKE ALL ON SEQUENCE %s FROM PUBLIC, anon, authenticated, service_role',seq);
      EXECUTE format('GRANT USAGE,SELECT ON SEQUENCE %s TO service_role',seq);
    END IF;
  END LOOP;
END $$;
