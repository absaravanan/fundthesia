from pathlib import Path
import re, html
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_LEFT
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/fundthesia-system-design.pdf'
OUT.parent.mkdir(parents=True, exist_ok=True)
INK=HexColor('#152938'); BLUE=HexColor('#176B80'); LIGHT=HexColor('#EDF4F6'); GREY=HexColor('#51636D')
styles={
 'title':ParagraphStyle('title',fontName='Helvetica-Bold',fontSize=25,leading=29,textColor=INK,spaceAfter=10),
 'sub':ParagraphStyle('sub',fontName='Helvetica',fontSize=11,leading=15,textColor=GREY,spaceAfter=14),
 'h':ParagraphStyle('h',fontName='Helvetica-Bold',fontSize=12,leading=16,textColor=BLUE,spaceBefore=12,spaceAfter=7),
 'body':ParagraphStyle('body',fontName='Helvetica',fontSize=10,leading=14,textColor=INK,spaceAfter=8),
 'cell':ParagraphStyle('cell',fontName='Helvetica',fontSize=9,leading=12,textColor=INK),
 'th':ParagraphStyle('th',fontName='Helvetica-Bold',fontSize=9,leading=12,textColor=white),
 'ref':ParagraphStyle('ref',fontName='Helvetica',fontSize=8,leading=11,textColor=GREY,spaceBefore=10)}
story=[]; md=['# Fundthesia: system design\n\n29 November 2026\n']
def p(t,style='body'):
 story.append(Paragraph(html.escape(t),styles[style])); md.append(('## ' if style=='title' else '### ' if style=='h' else '')+t+'\n')
def page(n,title,sub):
 if story: story.append(PageBreak()); md.append('\n<!-- page break -->\n')
 p(f'{n+1:02d} / {title}','title'); p(sub,'sub')
def h(t): p(t,'h')
def table(headers,rows,widths):
 data=[[Paragraph(html.escape(str(x)),styles['th']) for x in headers]]+[[Paragraph(html.escape(str(x)),styles['cell']) for x in row] for row in rows]
 t=Table(data,colWidths=widths,hAlign='LEFT'); t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),BLUE),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),9),('RIGHTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),('ROWBACKGROUNDS',(0,1),(-1,-1),[LIGHT,white]),('LINEBELOW',(0,0),(-1,0),0.5,BLUE)])); story.append(t)
 md.append('| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+'\n'.join('| '+' | '.join(map(str,r))+' |' for r in rows)+'\n')
class Flow(Flowable):
 def __init__(self,items): Flowable.__init__(self); self.items=items; self.width=487; self.height=75
 def draw(self):
  c=self.canv; count=len(self.items); gap=16; w=(487-gap*(count-1))/count
  for i,(a,b) in enumerate(self.items):
   x=i*(w+gap); c.setFillColor(LIGHT); c.roundRect(x,8,w,58,7,fill=1,stroke=0)
   for text,y,sz,font in [(a,45,10,'Helvetica-Bold'),(b,28,8,'Helvetica')]:
    c.setFillColor(INK); c.setFont(font,sz); c.drawCentredString(x+w/2,y,text)
   if i<count-1:
    c.setStrokeColor(BLUE); c.line(x+w+3,37,x+w+gap-3,37); c.line(x+w+gap-7,41,x+w+gap-3,37); c.line(x+w+gap-7,33,x+w+gap-3,37)
def flow(items):
 story.append(Flow(items)); md.append('```mermaid\nflowchart LR\n'+'\n'.join(f'  N{i}["{a}: {b}"]'+(f' --> N{i+1}' if i<len(items)-1 else '') for i,(a,b) in enumerate(items))+'\n```\n')
from system_design_diagrams import build as build_architecture
architecture_pdf=build_architecture(ROOT, page_offset=1)
page(0,'Executive summary','Public AI research, interpreted for investment analysts and the AI team.')
p('Fundthesia tracks what frontier AI labs and their researchers publish. For investment analysts, it connects developments to public companies and disclosed fund holdings. For the AI team, it identifies models and techniques worth testing. Both audiences use the same sources and extracted findings, with different rankings and reports.')
h('How it works')
p('The pipeline collects and saves sources, groups related publications, extracts claims, checks their support and ranks them for each audience. An investigation agent can read further saved sources when a question needs several steps. Reports include the finding, its implications, a proposed action and what would change the conclusion.')
h('Deployment')
p('A React interface talks to one FastAPI application; a separate worker runs scheduled collection and research, using PostgreSQL for application data and queued jobs, a blob store for captured files, and one gateway for model calls and budgets.')
h('Current implementation')
table(['Working in the demo','Limitations'],[
 ['Shared research pipeline, cited findings, both audience reports and a browsable Directory.','Source and contributor coverage are partial. Processing is unresolved for 670 source versions.'],
 ['26 historical audience reports, four substantive examples and dated fund comparisons.','The reports were produced retrospectively. Fund analysis uses partial, dated public disclosures.'],
 ['Scheduler and recovery checks, in-app alert delivery, and an AI-reviewed evaluation sample.','The alert test used simulated model responses. Human review, contributor-score validation and extended operation remain to be tested.']],[243,244])
h('Main trade-off')
p('Separate extraction, review and publication steps make failures easier to inspect and retry. They also create more state and validation code to maintain. The deployment stays small: one API, one worker and PostgreSQL.')
intro_story=list(story)
story.clear()
md.extend([
 '## 02 / System architecture\n',
 '![Full Fundthesia platform architecture](diagrams/fundthesia-platform-architecture.svg)\n',
 'The API serves the UI; the worker runs collection and research jobs. Both use PostgreSQL, saved source files and the model gateway. The boxes show modules within this application. Dashed boxes are optional services.\n',
 '## 03 / Research pipeline\n',
 '![Research flow with review, repair and delivery](diagrams/fundthesia-research-flow.svg)\n',
 'Intake removes background material before extraction. Claims that fail review are repaired or left pending. An investigation can add a synthesis, which must pass the same review. Supported findings feed audience rankings, fund assessments, reports and alerts. A finding can also be retained without sending a notification.\n',
])
page(3,'Design decisions','Models interpret the sources. Code checks references, permissions, dates and spending limits.')
table(['Decision','Alternative not taken','Consequence'],[
['Fixed pipeline with optional investigation','One autonomous agent controlling collection through publication','Failed steps can be retried independently. More intermediate state and validation code must be maintained.'],
['Models group events, assess support and rank findings','Keyword rules or similarity scores deciding relevance','Handles differences in meaning, but adds cost and model errors. Retrieval can still miss related sources.'],
['Saved source versions and separate publication, capture and decision times','Mutable latest documents or publication date alone','Makes historical inputs auditable. A source captured later cannot prove the system knew it at the time.'],
['Separate report fields for facts, interpretation and proposed tests','Free prose checked only for citation existence','Facts need source support. Proposed experiments are reviewed as suggestions, rather than mistaken for source claims.'],
['Save fund assessments against their exact inputs','Generate fresh implications on every page read','Opening a page makes no model calls. Changes to holdings, sources or model configuration require a new assessment.'],
['Keep disclosed holdings at their reported weights','Normalize top-ten weights to 100% or infer absent positions','Undisclosed positions remain unknown. Whole-fund risk and returns cannot be calculated.'],
['PostgreSQL for data and queued jobs','Require the full optional service stack','Fewer services to operate and restore. Throughput at larger volumes still needs testing.']],[153,150,184])
page(4,'Models and investigation','Model selection followed cost and observed failures; it has not been benchmarked systematically.')
table(['Task','Choice','Why / limitation'],[
['Intake, attribution, event membership, extraction, support, ranking, fund review','DeepSeek v4.1 Flash (1017)','Low-cost structured calls for the high-volume stages. Writers and reviewers use the same model family, so errors may be correlated.'],
['Reader-facing report writing + review','anthropic/claude-sonnet-5.5','Selected after cheaper report attempts misattributed claims and failed to correct them reliably.'],
['Candidate retrieval','BGE-small-en-v1.5; hash-based fallback in the offline demo','Finds candidate sources; the model decides whether they describe the same event. The hash fallback keeps offline retrieval available but loses semantic matching.'],
['Coding and offline AI evaluation','Codex assistants','Used for implementation and the initial evaluation. The evaluation model snapshot was unavailable, limiting reproducibility.']],[131,161,195])
h('When investigation uses an agent')
flow([('Search / read','eligible captured evidence'),('Capture quote','exact source text'),('Finish','synthesis / no finding')])
p('The agent chooses its next source after reading the previous one. It can search saved material and capture quotes, but cannot browse the network. Default limits are 6 rounds, 60 sources and $0.05. Its conclusions pass through the same checks as other findings.')
h('Failure handling')
p('Provider errors, invalid responses and failed source checks leave work pending. Claims and reports allow one repair attempt, followed by the same checks. In the offline demo, an exact cached response is reused when available; otherwise the request remains pending.')
p('Prompts distinguish facts from implications and allow a no-finding result. Repair instructions preserve qualifications such as planned versus completed releases and the scope of a benchmark.')
page(5,'Research examples','Four examples of how a source becomes a research question or a proposed experiment.')
table(['Finding','Suggested action','Qualification'],[
['IREN: $20.3bn backlog; one five-year contract has 90% GPU-capex prepayment.','Check how much financing is still needed and when capacity must be delivered. GTL has disclosed IREN exposure; Global Multi Asset has no supported exposure in the available disclosures.','Prepayment applies to one contract. GTL lists IREN at 8.7%; the import assumes a total-NAV denominator that the PDF does not explicitly confirm. Other holdings may be undisclosed.'],
['Mistral ML4: October article describes 1T total / 52bn active parameters and promises weights by month-end.','Check whether the weights and licence are available, then compare quality and cost on a fixed set of internal tasks.','A release promise is not proof of delivery. Vendor benchmarks do not establish production suitability.'],
['Fortran migration: reported first sprint converts 40k of 300k lines with human-supervised coder/tester/reviewer agents.','Pilot one self-contained module with behavioral parity checks and measured human review effort.','Mistral reports this result from one engagement. Repeatability and the amount of human review still need testing.'],
['Sakana symposium: planned Sawara Small pre-training and conditional spring 2027 release.','Watch for released weights and technical results before planning a trial. Track Robert Tjarko Lange separately for his own contributions.','The release is conditional. The Sawara announcement is attributed to Takuya Akiba; Lange is tracked separately as a symposium contributor.']],[163,164,160])
page(6,'Evaluation','The initial evaluation used AI reviewers. Human review is still pending.')
flow([('Freeze','code + config + sources'),('Blind review','opaque IDs; AI proxy'),('Score','locked labels + checks')])
table(['Question','Observed result','What this changes'],[
['Extraction: 30 random accepted findings','27/30 fully supported; 3 partly. Dates/numbers: 30/30. Attribution: 29 yes, 1 unclear.','Review the wording of claims as well as their citations, especially scope, attribution and timing.'],
['Ranking: top 10 vs random eligible 10','Investment useful: 9/10 vs 0/10. AI team: 10/10 vs 10/10. Useful = rubric ≥2/3.','The investment ranking separated the samples. The AI-team ranking did not at this threshold.'],
['Missed useful inputs','Excluded: 3 useful /20, 5 unclear. Unresolved: 5 useful /10, 4 unclear.','Some useful material is being lost. Examine exclusions and processing failures separately; these samples do not measure overall recall.'],
['Novelty','28/30 unclear; only 2 resolved positives','Reviewers need earlier event history to judge whether a finding is new.'],
['Report value: 6 paired AI reviews','Brief preferred 6/6; fully supported 4/6 vs evidence digest 6/6','Keep source qualifications when turning a digest into an actionable brief.']],[133,183,171])
h('Ground truth and hallucination controls')
p('The evaluation contains 94 items, 128 sources and 374 quotes. Three AI reviewers each rated a different subset against the same fixed rubric, giving one judgment per item. This checks neither human agreement nor agreement between reviewers. The next evaluation needs two human raters and a review of their disagreements.')
p('Code checks the source, exact quotation and whether it was eligible at the decision time. A model checks whether the claim follows from it. Failures included dropping a benchmark qualification, presenting a planned rollout as completed, and confusing CLI and Action timeout flags.')
h('Repair experiment')
p('In a ten-item offline comparison, AI reviewers rated 8/10 claims supported with the old repair prompt and 10/10 with the revised prompt. The revised answer was always shown first, which may have biased the result. Repeat with randomized order and an untouched sample before drawing a conclusion.')
page(7,'Cost and spending controls','Recorded model spend was $23.70. Including an estimated $25 for the X (Twitter) API brings the subtotal to about $48.70. The X charge still needs receipt confirmation; coding-tool charges are excluded.')
table(['Service / workflow','Cost','What the number covers'],[
['X (Twitter) API','$25 estimated','Source access; amount pending receipt confirmation.'],
['28 Nov 10:47 → 29 Nov 04:51 UTC','$23.6973','16,206 calls; 306 app-cache hits. 85.854M input + 9.542M output tokens on non-cache calls.'],
['Weekly sampling: 39 items','$0.11279','$0.00289 per sampled item in this 39-item run.'],
['Investigation ending no finding','$0.00265','One investigation. Including an earlier attempt, the test series cost $0.01620.'],
['Actionable-report development series','$0.85447','Earlier development and rejected attempts; not the cost of one accepted report.'],
['Final two-fund refresh attempts','$0.00977','Two fund-assessment refreshes, including retries.']],[166,82,239])
p('The workflow examples above are included in the model-spend total; they are not additional charges.')
h('Token planning assumptions per workflow')
table(['Workflow','Approximate input / output','Basis; not measured per-run usage'],[
['Six-call structured research path','32k / 3.6k','6 × corpus-wide non-cache mean: 5.4k input + 600 output per call. Different stages vary.'],
['Report writer + reviewer','20k / up to 6.5k','Assume 12k writer + 8k reviewer input; configured output caps 4k + 2.5k. Repairs add calls.'],
['Fund writer + reviewer','10.8k / 1.2k','2 × observed all-model mean; planning proxy only.']],[166,116,205])
p('Per-workflow token totals were not recorded reliably. These estimates use average call sizes and configured output limits; actual usage varies with source length and repairs.')
flow([('Reserve','before dispatch'),('Record','actual usage / errors'),('Settle','or keep uncertain')])
p('Batching intake and caching identical requests reduce repeated calls. More expensive models are used for reports, after extraction and ranking. Filtering more aggressively could lower cost, but the missed-input evaluation shows why that needs a quality check first.')
page(8,'Implementation and verification','An isolated database kept collection and verification separate from the demo.')
p('Three coding-agent tasks shared a checkout. A coordinator checked their interfaces and built the combined application from a clean checkout. API reads, browser checks and source comparisons then exercised the report and portfolio workflows.')
table(['Agents / checks','What they established','What they did not establish'],[
['Focused existing checks, compile and UI build','Compatible code paths and buildable UI','Research quality or production reliability'],
['Bounded real calls, API reads, source comparisons and browser inspection','Working reports and fund assessments with inspectable sources','Complete coverage or unattended stability'],
['Saved-result audit','Saved reports and fund assessments still match their reviewed inputs','That every accepted claim is true'],
['Offline evaluation audit and reproduction','123 arithmetic, schema, baseline and holdout checks; reproducible result files','Correctness of AI judgments or independent human agreement']],[170,158,159])
h('Failures that changed the implementation')
table(['Failure','Change'],[
['A role override selected the wrong report model','Separate writer and reviewer profiles, and record the model actually used.'],
['Exact extracts lost table units and footnotes','Retain headers and qualifications. Exact matching alone cannot detect missing context.'],
['Review approved a claim attributed to the wrong team','Require source text supporting the attribution; retain the rejected version and correction.'],
['Historical processing repeatedly retried the same failed inputs','Track completion per source version and move unresolved failures to a separate retry list.'],
['A provider spending limit rejected calls with reserved budgets','Record reservations before dispatch, stop on account-limit errors, and release funds only when rejection is confirmed.']],[192,295])
page(9,'Remaining work','Reports and fund assessments work; incomplete source processing and unvalidated rankings limit their usefulness.')
table(['Implemented','Still incomplete'],[
['Processing attempted for 6,524 source versions; 5,854 reached a final processing state.','670 remain unresolved. The completed total includes 2,042 intake decisions and 3,812 downstream completions, not just accepted findings.'],
['Audience reports, dated fund comparisons, person-linked research and recurring scheduler checks.','Full channel coverage, general transcription and extended unattended operation.'],
['Alert path: publication proof, send ledger and duplicate-send prevention.','Delivery was tested with simulated model responses. The real IREN example was routed for investigation rather than an alert.'],
['Restorable demo with sources, published findings and rejected versions.','The demo uses cached responses and has collection disabled.']],[243,244])
p('The evaluation does not yet measure investment returns or the accuracy of advance forecasts.')
h('Next steps')
p('1. Have an investment analyst and an AI engineer review the saved evaluation sample. Check claim support, useful actions and missed findings. Add earlier event history for novelty judgments and validate contributor rankings separately.')
p('2. Diagnose the 670 unresolved source versions, recover missing text where possible, and retry failures. Run collection unattended and measure failed jobs, recovery time and delay from publication to a usable finding.')
p('3. Compare a weekly briefing with the raw-source workflow: time to identify useful developments, unsupported claims, and actions the reader would take. This tests whether the product saves research effort.')
h('Planned simplification')
p('The next refactor would organize the 19-step preset into five modules: collection, event grouping, extraction, review and delivery. Individual steps would keep their retry points. Shared source checks would replace duplicated validation, while claim, report and fund-review policies would remain separate.')
def footer(c,doc):
 c.setFont('Helvetica',8); c.setFillColor(GREY); c.drawString(54,31,'FUNDTHESIA  /  SYSTEM DESIGN  /  29 NOV 2026'); c.drawRightString(541,31,str(doc.page+3))
body_path=ROOT/'tmp/pdfs/system-design-body.pdf'
body_path.parent.mkdir(parents=True, exist_ok=True)
doc=SimpleDocTemplate(str(body_path),pagesize=(595.28,841.89),leftMargin=54,rightMargin=54,topMargin=48,bottomMargin=49,title='Fundthesia | System design',author='Fundthesia')
doc.build(story,onFirstPage=footer,onLaterPages=footer)
from pypdf import PdfWriter
intro_path=ROOT/'tmp/pdfs/system-design-summary.pdf'
def intro_footer(c,doc):
 c.setFont('Helvetica',8); c.setFillColor(GREY); c.drawString(54,31,'FUNDTHESIA  /  SYSTEM DESIGN  /  29 NOV 2026'); c.drawRightString(541,31,'1')
SimpleDocTemplate(str(intro_path),pagesize=(595.28,841.89),leftMargin=54,rightMargin=54,topMargin=48,bottomMargin=49).build(intro_story,onFirstPage=intro_footer,onLaterPages=intro_footer)
merged=PdfWriter()
merged.append(str(intro_path))
merged.append(str(architecture_pdf))
merged.append(str(body_path))
merged.add_metadata({'/Title':'Fundthesia | System design','/Author':'Fundthesia'})
with OUT.open('wb') as target: merged.write(target)
(ROOT/'docs/DESIGN.md').write_text('\n'.join(md))
print(OUT)
