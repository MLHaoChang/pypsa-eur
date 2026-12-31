cd /tmp/claude-0/s/731654885884/scratchpad/tplpics && node_modules/.bin/esbuild site3d/main.js --bundle --minify --format=esm --outfile=site3d/out.js --log-level=warning && python3 -c "
p=open('site3d/page.html').read();j=open('site3d/out.js').read().replace('</script','<\\\\/script');open('site3d/index.html','w').write(p.replace('/*JS*/',j))" && ls -la site3d/index.html
