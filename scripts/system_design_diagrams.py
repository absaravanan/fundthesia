"""Vector architecture plates. Native PDF text + SVGs editable in Figma.

Coordinates are in a top-left 1500 x 850 design space. No external fonts,
network calls, generated bitmap imagery or optional diagram services required.
"""
from pathlib import Path
from math import atan2, cos, sin, pi
from reportlab.graphics.shapes import Drawing, Rect, String, Line, PolyLine, Polygon, Circle
from reportlab.graphics import renderPDF, renderSVG
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.colors import HexColor, Color

W,H=1500,850
C={'ink':'#14283F','muted':'#597085','line':'#94A8BA','blue':'#3266CA','bluebg':'#EEF4FF',
   'teal':'#127B72','tealbg':'#ECF8F4','purple':'#7953AB','purplebg':'#F5F0FB',
   'amber':'#9A6525','amberbg':'#FFF7EA','greybg':'#F5F7FA','border':'#D9E3EC','white':'#FFFFFF'}
class Plate:
 def __init__(self):
  self.d=Drawing(W,H)
 def rect(self,x,y,w,h,fill='white',stroke='border',r=12,dash=False):
  self.d.add(Rect(x,H-y-h,w,h,rx=r,ry=r,fillColor=HexColor(C.get(fill,fill)),strokeColor=HexColor(C.get(stroke,stroke)),strokeWidth=1.4,strokeDashArray=[6,5] if dash else None))
 def text(self,x,y,text,size=18,color='ink',bold=False,anchor='start'):
  self.d.add(String(x,H-y,text,fontName='Helvetica-Bold' if bold else 'Helvetica',fontSize=size,fillColor=HexColor(C.get(color,color)),textAnchor=anchor))
 def lines(self,x,y,lines,size=17,color='muted',leading=24):
  for i,s in enumerate(lines): self.text(x,y+i*leading,s,size,color)
 def label(self,x,y,label,color='muted'):
  self.text(x,y,label,14,color,True)
 def card(self,x,y,w,h,title,lines=(),tone='blue',tag=None,dash=False):
  # Shadow is subtle and remains vector, rather than a raster filter.
  self.rect(x,y+3,w,h,fill='#EDF0F4',stroke='#EDF0F4',r=13)
  self.rect(x,y,w,h,fill=tone+'bg' if tone!='grey' else 'greybg',stroke='border',dash=dash)
  self.d.add(Rect(x+15,H-y-29,5,13,rx=2,fillColor=HexColor(C.get(tone,C['muted'])),strokeColor=None))
  title_size=min(19, (w-45)/max(1,stringWidth(title,'Helvetica-Bold',19))*19)
  self.text(x+29,y+29,title,title_size,'ink',True)
  for i,line in enumerate(lines):
   size=min(16.5,(w-38)/max(1,stringWidth(line,'Helvetica',16.5))*16.5)
   self.text(x+19,y+55+i*23,line,size,'muted')
  if tag: self.text(x+w-16,y+27,tag,12,tone,True,'end')
 def arrow(self,points,color='line',dash=False,label=None,lx=None,ly=None):
  pts=[]
  for x,y in points: pts.extend([x,H-y])
  self.d.add(PolyLine(pts,strokeColor=HexColor(C.get(color,color)),strokeWidth=1.8,strokeDashArray=[5,4] if dash else None,fillColor=None))
  x,y=points[-1]; px,py=points[-2]; a=atan2(y-py,x-px)
  tri=[x,H-y]
  for a2 in [a+pi-.45,a+pi+.45]: tri.extend([x+8*cos(a2),H-(y+8*sin(a2))])
  self.d.add(Polygon(tri,fillColor=HexColor(C.get(color,color)),strokeColor=None))
  if label: self.text(lx,ly,label,13,'muted')

def architecture():
 p=Plate()
 # Core is a process/deployment boundary, not a separate service per box.
 p.rect(275,0,950,764,'#FAFCFE','border',18)
 p.label(295,23,'FUNDTHESIA CORE', 'blue'); p.text(1204,23,'Logical modules; API + worker processes',13,'muted',anchor='end')
 p.card(297,39,906,91,'Product UI  /  React',[
  'Overview  ·  Research  ·  Directory  ·  Portfolio  ·  Theses  ·  Trends',
  'Monitoring  ·  Research tasks  ·  Drafts  ·  Reports  |  Console for operators'],tone='blue')
 p.arrow([(750,130),(750,160)],'blue',label='HTTPS / API requests',lx=771,ly=150)
 p.card(297,160,906,76,'FastAPI  /  request & access boundary',[
  'Sessions + roles  ·  workspace / owner scope  ·  shared and private research'],tone='blue')
 p.arrow([(750,236),(750,265)],'blue')
 p.label(300,282,'APPLICATION SERVICES')
 p.card(297,295,286,109,'Research & knowledge',[
  'Directory + entity identities', 'Evidence, findings, theses'],tone='blue')
 p.card(607,295,286,109,'Portfolio & analysis',[
  'Holdings + issuer research', 'Valuation, scenarios, risk'],tone='blue')
 p.card(917,295,286,109,'Chat, reports & delivery',[
  'Research chat + drafts', 'Publication + outbox'],tone='blue')
 p.arrow([(750,404),(750,452)],'blue',label='enqueue / run / resume',lx=772,ly=432)
 p.label(300,449,'EXECUTION  /  WORKER + SCOPED INTERACTIVE RUNS')
 p.card(297,467,286,111,'Connectors',[
  'Fetch, paginate, checkpoint', 'Source and quota boundaries'],tone='teal')
 p.card(607,467,286,111,'Scheduler + workflows',[
  'Postgres jobs / Procrastinate', 'Versioned steps + checkpoints'],tone='teal')
 p.card(917,467,286,111,'Agent runtime',[
  'Tools, permissions, memory', 'Bounded loops + approvals'],tone='purple')
 p.arrow([(607,516),(583,516)],'teal')
 p.arrow([(893,516),(917,516)],'purple')
 p.arrow([(440,578),(440,622)],'teal',label='capture',lx=455,ly=603)
 p.arrow([(750,578),(750,622)],'teal',label='state / receipts',lx=765,ly=603)
 p.arrow([(1060,578),(1060,622)],'purple',label='agent calls',lx=1075,ly=603)
 p.arrow([(870,578),(870,594),(941,594),(941,622)],'purple',label='step calls',lx=879,ly=587)
 p.card(297,622,596,118,'Shared data plane',[
  'Postgres + pgvector: research, holdings, config, jobs, ledgers',
  'File / blob storage: captured bytes, PDFs and attachments',
  'API and worker use the same scoped stores'],tone='teal')
 p.card(917,622,286,118,'LLM gateway',[
  'Resolve model + prompt', 'Reserve, cache, validate', 'Record usage + provenance'],tone='purple')
 p.arrow([(917,710),(893,710)],'purple',label=None)
 p.text(300,758,'Shared controls: evaluations  ·  usage / cost  ·  audit  ·  monitoring',14,'muted')
 # External inputs / services.
 p.label(18,66,'PEOPLE & CONFIGURATION')
 p.card(17,82,228,94,'Analysts & operators',['Research, review, configure'],tone='grey')
 p.arrow([(245,108),(297,108)],'blue')
 p.card(17,220,228,135,'Versioned packs',[
  'Prompts + model profiles', 'Agents + workflow presets', 'Audiences + capabilities'],tone='grey')
 p.text(20,380,'Configuration is resolved by',14,'muted')
 p.text(20,401,'API, workflows and agents.',14,'muted')
 p.label(18,449,'EXTERNAL EVIDENCE')
 p.card(17,467,228,143,'Public sources',[
  'Official sites / RSS', 'GitHub, HF, arXiv, X', 'Jobs, filings, disclosures', 'Coverage is source-specific'],tone='grey')
 p.arrow([(245,516),(297,516)],'teal',label='fetch',lx=254,ly=502)
 p.card(17,650,228,90,'Accepted imports',[
  'Dated holdings + provenance', 'No inferred private book'],tone='grey')
 p.arrow([(245,695),(297,695)],'teal')
 p.label(1255,282,'EXTERNAL DESTINATIONS')
 p.card(1255,295,228,109,'Delivery adapters',[
  'Configured notifications', 'Transport receipts', 'Not every run sends'],tone='grey')
 p.arrow([(1203,350),(1255,350)],'blue')
 p.card(1255,467,228,111,'Optional tools',[
  'Browser / sandbox / MCP', 'Explicit tool permissions', 'Full profile / configured'],tone='grey',dash=True)
 p.arrow([(1203,516),(1255,516)],'purple',dash=True)
 p.card(1255,622,228,118,'Model providers',[
  'OpenRouter adapter', 'DeepSeek / Anthropic', 'As configured per profile'],tone='grey')
 p.arrow([(1203,672),(1255,672)],'purple')
 p.rect(17,785,1466,51,'greybg','border',10,dash=True)
 p.text(33,807,'OPTIONAL INFRASTRUCTURE',13,'muted',True)
 p.text(291,807,'Redis  ·  MLflow  ·  MinIO / S3  ·  browser service  ·  sandbox  ·  MCP server',16,'muted')
 p.text(33,826,'Core execution does not require these services. Arrows show selected calls / data transfers; shared bands show common responsibilities.',13,'muted')
 return p.d

def research_flow():
 p=Plate()
 p.label(24,23,'01  COLLECT & INTERPRET','teal')
 p.card(24,45,260,126,'Capture evidence',[
  'Fetch + immutable version', 'Publication vs observation time', 'Source ID, hash, coverage'],tone='teal')
 p.card(357,45,260,126,'Intake & event grouping',[
  'Process / background / exclude', 'Bounded candidate retrieval', 'LLM decides event membership'],tone='purple')
 p.card(690,45,260,126,'Read & assess',[
  'Source-bound claims + quotes', 'Entity and numeric context', 'Relevance is a model judgment'],tone='purple')
 p.card(1023,45,453,126,'Evidence gate',[
  'Code: identity, exact quote, source / decision clocks',
  'Model: support, scope, actors, causal meaning',
  'High priority never overrides failed evidence'],tone='blue')
 for a,b in [(284,357),(617,690),(950,1023)]:p.arrow([(a,106),(b,106)],'teal')
 p.arrow([(487,171),(487,266)],'amber',label='terminal intake decision',lx=503,ly=223)
 p.card(357,266,260,103,'Background / excluded',[
  'Retained intake receipt', 'Not downstream verification'],tone='amber')
 p.arrow([(1120,171),(1120,205),(820,205),(820,266)],'amber',label='unsupported / uncertain',lx=847,ly=228)
 p.card(690,266,260,103,'Repair or remain pending',[
  'Bounded repair; same gates', 'Unresolved is not irrelevant'],tone='amber')
 p.arrow([(950,319),(986,319),(986,143),(1023,143)],'amber',dash=True)
 p.text(965,342,'retry',12,'amber')
 p.arrow([(1320,171),(1320,266)],'blue',label='passes',lx=1336,ly=224)
 p.card(1023,266,453,103,'Supported finding pool',[
  'Retained support status + exact evidence lineage',
  'Shared input to analysis and audience ranking'],tone='blue')
 p.label(24,427,'02  INVESTIGATE OR ACT','blue')
 p.card(24,455,260,121,'Dated public holdings',[
  'Accepted immutable snapshot', 'Effective date + source', 'Top-ten disclosure is partial'],tone='teal')
 p.card(357,455,260,121,'Fund implications',[
  'Accepted finding + exposure', 'Mechanism, horizon, falsifier', 'Separate source-support review'],tone='purple')
 p.card(690,455,260,121,'Optional investigation',[
  'Search / read captured evidence', 'Capture exact quotes', 'Synthesize or no finding'],tone='purple')
 p.card(1023,455,453,121,'Audience decision',[
  'Final publication gate + audience ranking',
  'Investment team / AI team',
  'Alert / digest / investigate / retain'],tone='blue')
 p.arrow([(1320,369),(1320,455)],'blue')
 p.arrow([(1023,345),(970,345),(970,480),(950,480)],'purple')
 # Optional synthesis returns to extraction / review, not directly to publication.
 p.arrow([(718,455),(718,402),(654,402),(654,220),(740,220),(740,171)],'purple',dash=True)
 p.text(659,390,'new synthesis',12,'purple')
 p.arrow([(1023,290),(1005,290),(1005,420),(487,420),(487,455)],'blue',label='retained finding',lx=517,ly=412)
 p.d.add(Circle(970,H-420,5,fillColor=HexColor(C['white']),strokeColor=None))
 p.d.add(Line(970,H-413,970,H-427,strokeColor=HexColor(C['purple']),strokeWidth=1.8))
 p.d.add(Circle(718,H-420,5,fillColor=HexColor(C['white']),strokeColor=None))
 p.d.add(Line(718,H-411,718,H-429,strokeColor=HexColor(C['purple']),strokeWidth=1.8,strokeDashArray=[5,4]))
 p.arrow([(284,515),(357,515)],'teal',label='join',lx=307,ly=499)
 p.label(24,647,'03  REVIEW, RETAIN & DELIVER','teal')
 p.card(24,672,593,119,'Portfolio research',[
  'Retain the assessment against its exact input fingerprint',
  'Changed finding / holdings / model config → pending refresh',
  'Read requests do not trigger model spend'],tone='teal')
 p.arrow([(487,576),(487,672)],'teal',label='review passes',lx=504,ly=625)
 p.card(690,672,376,119,'Reports & drafts',[
  'Typed facts, interpretation, tests, falsifiers',
  'Writer + review + publication checks',
  'Failed output stays blocked; repairs recheck'],tone='teal')
 p.card(1100,672,376,119,'Alerts & delivery',[
  'Approved content → outbox → adapter',
  'Send ledger + retry deduplication',
  'Generated content is not a sent message'],tone='teal')
 p.arrow([(1150,576),(1150,610),(878,610),(878,672)],'blue',label='digest / report',lx=907,ly=602)
 p.arrow([(1330,576),(1330,672)],'blue',label='alert',lx=1345,ly=625)
 p.text(24,827,'Every stage: workspace / owner scope  ·  budgets  ·  model-call receipts  ·  source chronology  ·  retained failures',16,'muted')
 return p.d

PLATES=[('fundthesia-platform-architecture','System architecture',
         'The API handles interactive requests. The worker runs scheduled jobs. Both share data, access checks and model budgets.',architecture,
         'Code: main.py; api/__init__.py; infra/jobs/app.py; worker.py; services/{workflow,agents_v2,llm,files}; docker-compose.yaml.'),
        ('fundthesia-research-flow','Research pipeline',
         'Sources are collected, interpreted and reviewed before they reach reports, fund assessments or alerts.',research_flow,
         'Code: packs/frontier/{pack.yaml,presets/frontier_events.yaml}; services/insights/{semantic,investigation,structured_report}; services/delivery/outbox.py.')]

def build(root, page_offset=0):
 out=root/'tmp/pdfs'; out.mkdir(parents=True,exist_ok=True)
 assets=root/'docs/diagrams'; assets.mkdir(parents=True,exist_ok=True)
 path=out/'fundthesia-architecture.pdf'; c=Canvas(str(path),pagesize=(841.89,595.28))
 c.setTitle('Fundthesia | Platform architecture and research flow')
 for i,(name,title,sub,fn,ref) in enumerate(PLATES,1):
  d=fn(); renderSVG.drawToFile(d,str(assets/(name+'.svg')))
  c.setFillColor(HexColor(C['ink'])); c.setFont('Helvetica-Bold',25); c.drawString(40,551,f'{i+page_offset:02d} / {title}')
  c.setFont('Helvetica',10); c.setFillColor(HexColor(C['muted']));c.drawString(40,528,sub)
  c.saveState(); c.translate(40,84); c.scale(.508,.508);renderPDF.draw(d,c,0,0);c.restoreState()
  c.setFont('Helvetica',8);c.drawString(40,29,'FUNDTHESIA  /  SYSTEM DESIGN  /  29 NOV 2026');c.drawRightString(802,29,str(i+page_offset))
  c.showPage()
 c.save()
 return path
