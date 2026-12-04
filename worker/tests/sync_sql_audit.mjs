// Run with PGLITE_MODULE pointing to scratch-installed @electric-sql/pglite/dist/index.js.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
process.on('uncaughtException', error => { console.error(error.message, error.where || ''); process.exit(1); });
const { PGlite } = await import(pathToFileURL(process.env.PGLITE_MODULE).href);
const db = new PGlite();
const root = new URL('../../', import.meta.url);
await db.exec('CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;');
await db.exec(fs.readFileSync(new URL('supabase/migrations/001_initial_schema.sql', root), 'utf8'));
await db.exec(`INSERT INTO competitions(code,name,country,flag_code,espn_slug) VALUES('EPL','EPL','GB','gb','epl');
INSERT INTO teams(id,name,short_name,abbreviation) VALUES('h','H','H','H'),('a','A','A','A');
INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc) VALUES('m','EPL','2026','h','a','2026-12-05T12:00:00Z');`);
const migrations = fs.readdirSync(new URL('supabase/migrations/', root)).filter(x => x.endsWith('_immutable_snapshot_sync.sql'));
assert.equal(migrations.length, 1);
await db.exec(fs.readFileSync(new URL('supabase/migrations/' + migrations[0], root), 'utf8'));
const archiveMigrations = fs.readdirSync(new URL('supabase/migrations/', root)).filter(x => x.endsWith('_prediction_input_sync.sql'));
assert.equal(archiveMigrations.length, 1);
await db.exec(fs.readFileSync(new URL('supabase/migrations/' + archiveMigrations[0], root), 'utf8'));
await db.exec('SET ROLE service_role');
const prediction = {match_id:'m',version:'H2',p_home:50,p_draw:25,p_away:25,lambda_home:1.5,lambda_away:1,top_scores:[],confidence:'Sedang',conclusion:'test',model_source:'test',created_at:'2026-12-01T12:00:00Z'};
const factor = {team:'home',direction:'up',category:'form',summary:'test',impact:'kecil',delta_pct:0,source_name:'test',source_url:null,source_date:null};
async function sync(p = prediction, factors = [factor]) {
  return (await db.query('SELECT * FROM public.sync_prediction_snapshot($1::jsonb,$2::jsonb)', [JSON.stringify(p),JSON.stringify(factors)])).rows[0];
}
const first = await sync();
assert.ok(first.id);
assert.equal((await sync()).id, first.id);
assert.equal((await db.query('SELECT count(*)::int n FROM prediction_factors')).rows[0].n, 1);
console.log('PASS immutable snapshot retries preserve remote ID and factors');
await db.exec("INSERT INTO availability(team_id,player_name,type,source) VALUES('h','Recovered','injury','official'),('h','Keep','injury','official')");
async function scoped(table_name, tombstones, rows) {
  return db.query('SELECT public.sync_scoped_rows($1,$2::jsonb,$3::jsonb)', [table_name,JSON.stringify(tombstones),JSON.stringify(rows)]);
}
await scoped('availability', [{team_id:'h',player_name:'Recovered'}], []);
assert.deepEqual((await db.query('SELECT player_name FROM availability')).rows, [{player_name:'Keep'}]);
console.log('PASS explicit scoped tombstone preserves unseen remote rows');
await assert.rejects(() => sync({...prediction,conclusion:'changed'}), /immutable snapshot content mismatch/);
await assert.rejects(() => sync(prediction,[{...factor,summary:'changed'}]), /immutable snapshot content mismatch/);
assert.equal((await db.query('SELECT conclusion FROM predictions WHERE id=$1',[first.id])).rows[0].conclusion,'test');
console.log('PASS changed snapshot or factors rejected without mutation');
const second = await sync({...prediction,created_at:'2026-12-02T12:00:00Z'});
const older = await sync({...prediction,created_at:'2026-11-30T12:00:00Z'});
await sync({...prediction,version:'H1',created_at:'2026-12-05T12:00:00Z'});
await sync({...prediction,version:'LINEUP',created_at:'2026-12-04T12:00:00Z',model_source:'backfill'});
await sync({...prediction,version:'LINEUP',created_at:'2026-12-04T13:00:00Z',model_source:'live'});
assert.deepEqual((await db.query('SELECT id FROM predictions WHERE is_latest')).rows,[{id:second.id}]);
assert.equal((await db.query('SELECT count(*)::int n FROM predictions')).rows[0].n,6);
assert.ok(older.id > second.id);
const tied = await sync({...prediction,version:'H1',created_at:'2026-12-02T12:00:00Z'});
assert.deepEqual((await db.query('SELECT id FROM predictions WHERE is_latest')).rows,[{id:tied.id}]);
console.log('PASS all snapshots retained; timestamp then ID latest ignores backfill/live/postkickoff');
const before = (await db.query('SELECT count(*)::int n FROM predictions')).rows[0].n;
await assert.rejects(() => sync({...prediction,created_at:'2026-12-03T12:00:00Z'}, [factor,{...factor,team:'invalid'}]), /check constraint/);
assert.equal((await db.query('SELECT count(*)::int n FROM predictions')).rows[0].n,before);
assert.deepEqual((await db.query('SELECT id FROM predictions WHERE is_latest')).rows,[{id:tied.id}]);
console.log('PASS second factor error rolls back new prediction, factors, latest');
await assert.rejects(() => scoped('availability', [{team_id:'h',player_name:'Keep'}], [{team_id:'h',player_name:'bad',type:'invalid',importance:'rotation',source:'official',updated_at:'2026-12-01'}]), /check constraint/);
assert.deepEqual((await db.query('SELECT player_name FROM availability')).rows,[{player_name:'Keep'}]);
for (const bad of [{team_id:'h'}, {team_id:'h',player_name:'Keep',extra:'bad'}, {team_id:null,player_name:'Keep'}]) {
  await assert.rejects(() => scoped('availability',[bad],[]), /tombstone key/);
}
await assert.rejects(() => scoped('predictions',[],[]), /unsupported sync scope/);
await assert.rejects(() => scoped('availability; DROP TABLE teams',[],[]), /unsupported sync scope/);
console.log('PASS scoped delete/upsert rollback and malformed/injected keys rejected');
for (const table of ['head_to_head','lineups','standings','backtest_results','evaluations']) await scoped(table,[],[]);
assert.equal((await db.query('SELECT sync_schema_version() AS version')).rows[0].version,2);
await db.exec('RESET ROLE; SET ROLE anon');
assert.equal((await db.query('SELECT count(*)::int n FROM predictions')).rows[0].n,before);
await assert.rejects(() => sync(), /permission denied for function/);
await assert.rejects(() => scoped('availability',[],[]), /permission denied for function/);
await assert.rejects(() => db.query('SELECT sync_schema_version()'), /permission denied for function/);
await assert.rejects(() => db.exec("DELETE FROM predictions"), /permission denied/);
await assert.rejects(() => db.exec("SELECT nextval('predictions_id_seq')"), /permission denied/);
await db.exec('RESET ROLE; SET ROLE authenticated');
await assert.rejects(() => sync(), /permission denied for function/);
await assert.rejects(() => db.exec("UPDATE availability SET detail='bad'"), /permission denied/);
await db.exec('RESET ROLE');
const security = (await db.query("SELECT bool_and(NOT prosecdef) AS invoker FROM pg_proc WHERE proname IN ('sync_prediction_snapshot','sync_scoped_rows','sync_schema_version')")).rows[0];
assert.equal(security.invoker,true);
assert.equal((await db.query("SELECT bool_and(relrowsecurity) enabled FROM pg_class WHERE relname IN ('predictions','prediction_factors','availability','evaluations')")).rows[0].enabled,true);
console.log('PASS service-only SECURITY INVOKER RPCs, public SELECT, denied public writes/sequences, RLS retained');
await db.exec("SET ROLE service_role; UPDATE matches SET ext_ids='{\"prediction_valid_after\":\"2026-12-03T12:00:00Z\"}' WHERE id='m'");
await sync(prediction);
assert.equal((await db.query('SELECT count(*)::int n FROM predictions WHERE is_latest')).rows[0].n, 0);
await scoped('team_form',[],[]);
await db.exec("INSERT INTO pipeline_runs(job_name,status,ran_at) VALUES('predict','OK','2026-12-01') ON CONFLICT(job_name,ran_at) DO UPDATE SET status=excluded.status");
console.log('PASS fixture correction invalidates latest without changing immutable snapshots; team form deletes and job retry keys supported');
const artifact = '{\n  "schema_version": 1, "private": "LLM raw café"\n}\n';
const sha256 = text => createHash('sha256').update(text, 'utf8').digest('hex');
async function archive(id = first.id, version = 1, text = artifact, digest = sha256(text)) {
  return db.query('SELECT public.sync_prediction_input($1,$2,$3,$4)', [id,version,text,digest]);
}
await archive();
await archive();
assert.deepEqual((await db.query('SELECT * FROM prediction_inputs')).rows, [{prediction_id:first.id,schema_version:1,artifact,sha256:sha256(artifact)}]);
await assert.rejects(() => archive(first.id,1,artifact + ' '), /immutable archive content mismatch/);
await assert.rejects(() => archive(second.id,1,artifact,'0'.repeat(64)), /archive/);
await assert.rejects(() => archive(second.id,2), /archive/);
for (const text of ['not json','[]','{}','{"schema_version":true}','{"schema_version":2}','{"schema_version":1,"x":NaN}']) {
  await assert.rejects(() => archive(second.id,1,text), /archive|json/i);
}
await assert.rejects(() => archive(999999), /archive|foreign key/);
await assert.rejects(() => archive(null), /archive/);
await assert.rejects(() => db.exec('UPDATE prediction_inputs SET artifact=artifact'), /immutable/);
await assert.rejects(() => db.exec('DELETE FROM prediction_inputs'), /immutable/);
await db.exec('RESET ROLE');
await assert.rejects(() => db.exec('TRUNCATE prediction_inputs'), /immutable/);
await db.exec('SET ROLE service_role');
assert.equal((await db.query('SELECT count(*)::int n FROM prediction_inputs')).rows[0].n,1);
console.log('PASS private archive exact UTF-8 TEXT/SHA256, idempotent retries, mismatch/invalid rejection, immutable rows');
for (const role of ['anon','authenticated']) {
  await db.exec('RESET ROLE; SET ROLE ' + role);
  await assert.rejects(() => archive(), /permission denied for function/);
  await assert.rejects(() => db.query('SELECT * FROM prediction_inputs'), /permission denied/);
  await assert.rejects(() => db.exec('DELETE FROM prediction_inputs'), /permission denied/);
}
await db.exec('RESET ROLE');
assert.equal((await db.query("SELECT relrowsecurity FROM pg_class WHERE oid='public.prediction_inputs'::regclass")).rows[0].relrowsecurity,true);
assert.equal((await db.query("SELECT prosecdef FROM pg_proc WHERE proname='sync_prediction_input'")).rows[0].prosecdef,false);
console.log('PASS archive RPC service_role only; anon/authenticated denied archive reads/writes; RLS and SECURITY INVOKER');
await db.close();
