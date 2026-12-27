const { readFileSync, writeFileSync } = require('fs');

const data = readFileSync('/workspace/app/src/main.js', 'utf-8');

const writeData = data.replace(/export default /, 'const defaultExport = ').replace(/};/g, '}; // end of file');

writeFileSync('/workspace/app/src/main.js', writeData, 'utf-8');