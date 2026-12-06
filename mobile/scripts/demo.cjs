const { networkInterfaces } = require('node:os');
const { spawn } = require('node:child_process');
const { mkdir } = require('node:fs/promises');
const { isIPv4 } = require('node:net');
const path = require('node:path');
const QRCode = require('qrcode');

async function main() {
  const args = process.argv.slice(2);
  const option = (flag, fallback) => args.includes(flag) ? args[args.indexOf(flag) + 1] : fallback;
  const addresses = Object.entries(networkInterfaces()).flatMap(([name, rows]) =>
    (rows || []).filter(row => row.family === 'IPv4' && !row.internal).map(row => ({ name, ip: row.address })));
  const wifi = addresses.find(row => /wi-?fi|wlan|无线/i.test(row.name));
  const host = option('--host', wifi?.ip || (addresses.length === 1 && addresses[0].ip));
  const port = Number(option('--port', '8097'));
  if (!host || !isIPv4(host) || !addresses.some(row => row.ip === host)) {
    throw new Error('请用 --host 指定这台电脑的局域网 IPv4 地址。可选地址为 ' + addresses.map(row => row.name + ' ' + row.ip).join('，'));
  }
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('无效的端口。');
  const root = path.resolve(__dirname, '..');
  const directory = path.join(root, 'demo');
  const uri = 'exp://' + host + ':' + port;
  await mkdir(directory, { recursive: true });
  await QRCode.toFile(path.join(directory, 'iphone-qr.png'), uri, { width: 720, margin: 5, errorCorrectionLevel: 'M' });
  console.log(uri + '\n' + path.join(directory, 'iphone-qr.png'));
  if (args.includes('--qr-only')) return;
  const child = spawn(process.execPath, [require.resolve('expo/bin/cli'), 'start', '--go', '--lan', '--port', String(port)], {
    cwd: root, stdio: 'inherit', env: { ...process.env, EXPO_PUBLIC_DEMO_ONLY: '1', REACT_NATIVE_PACKAGER_HOSTNAME: host },
  });
  child.on('exit', code => { process.exitCode = code ?? 1; });
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
