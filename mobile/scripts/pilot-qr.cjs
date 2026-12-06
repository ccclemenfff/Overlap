// Uses the same local encoder as the Expo demo. The shared code contains only the entry URL.
const QRCode = require('qrcode');
const { URL } = require('node:url');
const [input, output] = process.argv.slice(2);
async function main() {
  if (!input || !output) throw new Error('Usage: node mobile/scripts/pilot-qr.cjs <pilot-url> <output.png>');
  const url = new URL(input);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search ||
      url.hash || !['/pilot', '/pilot/'].includes(url.pathname)) {
    throw new Error('Use the shared /pilot/ URL without credentials, query or fragment.');
  }
  url.pathname = '/pilot/';
  await QRCode.toFile(output, url.href, {type:'png', scale:10, margin:4, errorCorrectionLevel:'M'});
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
