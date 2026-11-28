#!/usr/bin/env node
/**
 * Start the Expo dev server under `caffeinate -ims` on macOS.
 *
 * The phone reconnects through Metro, so the Mac has to stay reachable while
 * the app is in use. `-i -m -s` covers idle system and disk sleep and (on AC)
 * system sleep; the display may still sleep. Off macOS, or with
 * FREEDA_KEEP_AWAKE=0, Expo starts unchanged.
 */
const { spawn } = require('node:child_process');

const args = ['expo', 'start', ...process.argv.slice(2)];
const awake = process.platform === 'darwin' && process.env.FREEDA_KEEP_AWAKE !== '0';
const command = awake ? 'caffeinate' : 'npx';
const commandArgs = awake ? ['-ims', 'npx', ...args] : args;

const child = spawn(command, commandArgs, { stdio: 'inherit' });

for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
  process.on(signal, () => child.kill(signal));
}

child.on('error', (error) => {
  console.error(`Could not start Expo: ${error.message}`);
  process.exit(1);
});

child.on('exit', (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  else process.exit(code ?? 0);
});