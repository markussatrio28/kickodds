-- Raw model inputs stay private; TEXT bytes, not jsonb formatting, define the checksum.
CREATE TABLE public.prediction_inputs (
  prediction_id integer PRIMARY KEY REFERENCES public.predictions(id) CHECK (prediction_id > 0),
  schema_version integer NOT NULL CHECK (schema_version = 1),
  artifact text NOT NULL,
  sha256 text NOT NULL,
  CONSTRAINT prediction_inputs_checksum CHECK (
    sha256 = pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(artifact, 'UTF8')), 'hex')),
  CONSTRAINT prediction_inputs_schema CHECK (
    jsonb_typeof(artifact::jsonb) = 'object'
    AND (artifact::jsonb->'schema_version')::text IS NOT DISTINCT FROM '1')
);
ALTER TABLE public.prediction_inputs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.prediction_inputs FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.prediction_inputs TO service_role;

CREATE FUNCTION public.prediction_inputs_immutable() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
BEGIN
  RAISE EXCEPTION 'prediction inputs immutable';
END;
$$;
REVOKE ALL ON FUNCTION public.prediction_inputs_immutable() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER prediction_inputs_no_mutation BEFORE UPDATE OR DELETE OR TRUNCATE
ON public.prediction_inputs FOR EACH STATEMENT EXECUTE FUNCTION public.prediction_inputs_immutable();

CREATE FUNCTION public.sync_prediction_input(prediction_id integer, schema_version integer, artifact text, sha256 text)
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
  stored public.prediction_inputs;
BEGIN
  IF prediction_id IS NULL OR prediction_id <= 0 OR schema_version IS DISTINCT FROM 1
     OR artifact IS NULL OR sha256 IS NULL
     OR sha256 IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(artifact, 'UTF8')), 'hex') THEN
    RAISE EXCEPTION 'invalid archive ID, schema or checksum';
  END IF;
  IF jsonb_typeof(artifact::jsonb) IS DISTINCT FROM 'object'
     OR (artifact::jsonb->'schema_version')::text IS DISTINCT FROM '1' THEN
    RAISE EXCEPTION 'invalid archive schema';
  END IF;
  INSERT INTO public.prediction_inputs VALUES(prediction_id,schema_version,artifact,sha256)
  ON CONFLICT ON CONSTRAINT prediction_inputs_pkey DO NOTHING;
  SELECT p.* INTO STRICT stored FROM public.prediction_inputs p
    WHERE p.prediction_id = sync_prediction_input.prediction_id;
  IF stored.schema_version IS DISTINCT FROM schema_version OR stored.artifact IS DISTINCT FROM artifact
     OR stored.sha256 IS DISTINCT FROM sha256 THEN
    RAISE EXCEPTION 'immutable archive content mismatch';
  END IF;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_prediction_input(integer,integer,text,text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sync_prediction_input(integer,integer,text,text) TO service_role;

CREATE OR REPLACE FUNCTION public.sync_schema_version() RETURNS integer
LANGUAGE sql SECURITY INVOKER SET search_path = '' AS $$ SELECT 2 $$;
REVOKE ALL ON FUNCTION public.sync_schema_version() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sync_schema_version() TO service_role;
