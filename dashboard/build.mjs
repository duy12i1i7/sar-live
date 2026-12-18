import {build} from 'esbuild'
import {copyFileSync, readFileSync, writeFileSync} from 'node:fs'
await build({entryPoints:['app.jsx'], bundle:true, outfile:'dist/app.js', minify:true,
  loader:{'.woff2':'dataurl','.woff':'dataurl'}, define:{'process.env.NODE_ENV':'"production"'}})
copyFileSync('index.html','dist/index.html')
const packages=['react','react-dom','scheduler','lucide-react','@fontsource/inter','@fontsource/jetbrains-mono']
writeFileSync('dist/NOTICE.txt',packages.map(name => name+'\n'+readFileSync('node_modules/'+name+'/LICENSE','utf8')).join('\n'))
