import re
src=open("soundcheck.py").read()
page=re.search(r'm\.PAGE = r"""(.*?)"""\n\nm\.run\(\)',src,re.S).group(1)
page=page.replace("(30 s)","(10 s)")
sim=open("demo_sim.js").read()
page=page.replace("<title>Sound Check</title>","<title>Sound Check demo</title>",1)
page=page.replace("<style>","<script>"+sim+"</script><style>",1)
open("SoundCheck-Demo.html","w").write(page)
print(len(page))
