import { existsSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../backend/', import.meta.url));
const local = join(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const python = process.env.PARITY_PYTHON ? resolve(process.env.PARITY_PYTHON) : local;
if (!existsSync(python)) {
  process.stderr.write('Create backend/.venv with Python 3.11 or set PARITY_PYTHON. See README.md.\n');
  process.exit(1);
}
const worker = spawn(python, ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1',
  '--port', process.env.PARITY_BACKEND_PORT ?? '8000', ...process.argv.slice(2)], {
  cwd: root, stdio: 'inherit', windowsHide: true,
});
process.on('SIGINT', () => worker.kill('SIGINT'));
process.on('SIGTERM', () => worker.kill('SIGTERM'));
worker.on('error', error => { process.stderr.write(error.message + '\n'); process.exitCode = 1; });
worker.on('exit', (code, signal) => { process.exitCode = code ?? (signal === 'SIGINT' ? 130 : 143); });
