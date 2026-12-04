// Run verification with NODE_OPTIONS="--require=./tests/offline-guard.js".
const fs = require('node:fs');
const path = require('node:path');
const envFile = value => /(^|[\\/])\.env(?:\.[^\\/]*)?$/.test(String(value));
for (const name of ['readFileSync', 'statSync', 'openSync']) {
  const original = fs[name];
  fs[name] = function (file, ...args) {
    if (envFile(file)) throw Object.assign(new Error('Environment files blocked during verification'), { code: 'ENOENT' });
    return original.call(this, file, ...args);
  };
}
const exists = fs.existsSync;
fs.existsSync = file => !envFile(file) && exists(file);
for (const name of ['readFile', 'stat', 'open']) {
  const original = fs.promises[name];
  fs.promises[name] = async function (file, ...args) {
    if (envFile(file)) throw Object.assign(new Error('Environment files blocked during verification'), { code: 'ENOENT' });
    return original.call(this, file, ...args);
  };
  const callbackOriginal = fs[name];
  fs[name] = function (file, ...args) {
    if (envFile(file)) return args.at(-1)(Object.assign(new Error('Environment files blocked during verification'), { code: 'ENOENT' }));
    return callbackOriginal.call(this, file, ...args);
  };
}
for (const key of ['SUPABASE_URL', 'NEXT_PUBLIC_SUPABASE_URL', 'SUPABASE_ANON_KEY', 'NEXT_PUBLIC_SUPABASE_ANON_KEY']) delete process.env[key];
process.env.KICKODDS_DB_PATH = path.join(process.env.TMPDIR, 'kickodds-verification-no-database');
process.env.NEXT_TELEMETRY_DISABLED = '1';
const sqlite = require('node:sqlite');
const DatabaseSync = sqlite.DatabaseSync;
sqlite.DatabaseSync = class extends DatabaseSync {
  constructor(file, options) {
    if (options?.readOnly !== true) throw new Error('Database writes blocked during verification');
    super(file, options);
  }
};
const blocked = () => { throw new Error('Network blocked during verification'); };
global.fetch = blocked;
for (const protocol of ['node:http', 'node:https']) {
  const api = require(protocol);
  api.request = blocked;
  api.get = blocked;
}
// Next build workers use local IPC; reject external sockets only.
const net = require('node:net');
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...args) {
  const target = Array.isArray(args[0]) ? args[0][0] : args[0];
  const host = typeof target === 'object' ? target.host : args[1];
  if (typeof target === 'object' && target.path || ['127.0.0.1', 'localhost', '::1'].includes(host)) return connect.apply(this, args);
  return blocked();
};
