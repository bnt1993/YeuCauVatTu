"""Chạy phần mềm thật, máy chủ Microsoft giả lập, đi hết các luồng."""
import io, json, os, re, sqlite3, subprocess, sys, tempfile, threading, time, urllib.parse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from PIL import Image
from openpyxl import load_workbook
A=str(Path(__file__).resolve().parent.parent); D=tempfile.mkdtemp(); LOG=os.path.join(D,'server.txt')
GOT=[]; FAIL={'on':False}
KHO={'scope':'','csv':'\ufeff"Mã SAP","Vị trí Bin","Tên vật tư","Mã phụ tùng","Số lượng","Đơn vị","Kiểu đặt hàng","Điểm đặt hàng lại","Lô đặt hàng tối thiểu","BM No"\r\n"10023451","A-01","Vòng bi 6308-2RS","",10,"PC","",,,"BT-03, BT-04"\r\n"10023451","A-02","Vòng bi 6308-2RS","",2.5,"PC","",,,""\r\n"10017820","B-07","Phớt chặn dầu, 40x62","",0,"PC","",,,""\r\n"\'-X9","C","\'=Mã lạ","",1,"PC","",,,""'}
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def reply(s,code,body,**h):
        d=body.encode(); s.send_response(code); s.send_header('Content-Length',str(len(d))); [s.send_header(k.replace('_','-'),v) for k,v in h.items()]; s.end_headers(); s.wfile.write(d)
    def do_GET(s):
        if s.headers.get('Cookie')!='sid=abc': return s.reply(401,'{"error":"Chưa đăng nhập"}')
        s.reply(200,json.dumps({'id':'xem','scope':KHO['scope']}) if s.path=='/api/me' else KHO['csv'])
    def kho(s,b):
        ok=s.headers.get('X-LX02-Request')=='1' and b.get('password')=='Xem@1234'
        s.reply(200 if ok else 401,'{"ok":1}' if ok else '{"error":"Sai ID hoặc mật khẩu"}',**({'Set_Cookie':'sid=abc; HttpOnly; SameSite=Strict; Path=/'} if ok else {}))
    def do_POST(s):
        if s.path in ('/api/login','/api/logout'): return s.kho(json.loads(s.rfile.read(int(s.headers['Content-Length']))))
        b=s.rfile.read(int(s.headers['Content-Length']))
        if 'token' in s.path:
            q=urllib.parse.parse_qs(b.decode()); ok=q['client_secret']==['bi-mat']
            out,code=({'access_token':'T','expires_in':3600},200) if ok else ({'error_description':'AADSTS7000215: Invalid client secret'},401)
        elif FAIL['on']: out,code={'error':{'code':'ErrorAccessDenied','message':'x'}},403
        else:
            assert s.headers['Authorization']=='Bearer T' and s.path=='/v1.0/users/vattu@congty.vn/sendMail',s.path
            m=json.loads(b)['message']; GOT.append((m['toRecipients'][0]['emailAddress']['address'],m['subject'],m['body']['content'])); out,code=None,202
        d=json.dumps(out).encode() if out else b''
        s.send_response(code); s.send_header('Content-Length',str(len(d))); s.end_headers(); s.wfile.write(d)
srv=HTTPServer(('127.0.0.1',9911),H); threading.Thread(target=srv.serve_forever,daemon=True).start()
env=dict(os.environ,PYTHONUTF8='1',VATTU_DATA=D,VATTU_PORT='8099',VATTU_LOGIN_URL='http://127.0.0.1:9911',VATTU_GRAPH_URL='http://127.0.0.1:9911',NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
p=subprocess.Popen([os.environ['VATTU_EXE'],'--khong-mo-web'] if os.environ.get('VATTU_EXE') else [sys.executable,'app.py'],cwd=A,env=env,stdout=open(LOG,'w'),stderr=subprocess.STDOUT)
import atexit; atexit.register(p.kill)      # không để máy chủ thử chạy sót khi có lỗi
U='http://127.0.0.1:8099'
for _ in range(150):
    try: requests.get(U+'/',timeout=1); break
    except Exception: time.sleep(.2)
n=0
def ok(c,msg):
    global n
    if not c: print('FAIL',msg); p.terminate(); sys.exit(1)
    n+=1
class C:
    def __init__(s): s.s=requests.Session(); s.s.trust_env=False
    def get(s,u,**k): return s.s.get(U+u,**k)
    def csrf(s,u='/dang-nhap'): return re.search(r'name="csrf" value="(\w+)"',s.get(u).text)[1]
    def post(s,u,data,src=None,**k):
        if isinstance(data,dict): data=dict(data,csrf=s.csrf(src or u))
        else: data=list(data)+[('csrf',s.csrf(src or u))]
        return s.s.post(U+u,data=data,**k)
ad=C(); r=ad.post('/cai-dat-lan-dau',dict(full_name='Quản Trị',username='admin',password='matkhau123',password2='matkhau123'))
ok('Tài khoản' in r.text and 'Còn thiếu' in r.text,'setup')
ok(C().get('/cai-dat-lan-dau').url.endswith('dang-nhap'),'setup closed')
def add(name,user,role,halls=('*',),email=True,expect=True):
    r=ad.post('/quan-tri/tai-khoan/moi',[('full_name',name),('username',user),('role',role),('email',f'{user}@congty.vn' if email else '')]+[('halls',h) for h in halls])
    m=re.findall(r'class="pw">([^<]+)<',r.text)
    if not expect: ok(r.status_code==422,'reject '+user); return
    ok(len(m)==2,'add '+user+r.text[-900:]); c=C(); c.post('/dang-nhap',dict(username=user,password=m[1]))
    ok('lần đăng nhập đầu' in c.get('/').text,'must change'); c.post('/doi-mat-khau',dict(current=m[1],password='matkhaumoi1',password2='matkhaumoi1')); return c
CFG=dict(base_url='http://10.0.0.5:8080',halls='Hall 1: KS, VK, TOOLROOM\nHall 2: MOLD',levels='9, 12, 13, 14, 16',units='PC, PAK, M, L, ROL, CAR',mail_mode='graph',mail_from='vattu@congty.vn',graph_tenant='t',graph_client='c',graph_secret='sai',smtp_security='starttls',remind_urgent='4',remind_normal='24',remind_from='0',remind_to='24')
def key(c): return re.search(r'submit_key" value="(\w+)"',c.get('/phieu/moi').text)[1]
X={'X-Requested-With':'fetch'}
def form(k,hall='Hall 1|KS',rows=(('0','10023451','Vòng bi 6308-2RS','4','PC','<b>n</b>'),),purpose=None,day='2026-12-29',urgent='1',extra={},**kw):
    d=[('submit_key',k),('urgent',urgent)]
    for i,r in enumerate(rows):
        r=list(r); r[2]=purpose if purpose and not i else r[2]
        d+=[('row',r[0]),(f'day_{r[0]}',day),(f'place_{r[0]}',hall)]+[(f'{a}_{r[0]}',v) for a,v in zip(('sap','name','qty','unit','note'),r[1:])]+[(f'{a}_{r[0]}',v) for a,v in extra.items()]
    return d
hung=add('Nguyễn Văn Hùng','hung','requester',['Hall 1'])
r=hung.post('/phieu/moi',form(key(hung)),headers=X); ok(r.status_code==409 and 'Nhân viên kho' in r.json()['errors'][0],'no approver blocks')
mai=add('Lê Thị Mai','mai','warehouse')
add('Y','y','sup',['Hall 1'],email=False,expect=False)
long_=add('Phạm Đức Long','long','sup',['Hall 1']); tai=add('Ngô Văn Tài','tai','sup',['Hall 1'])
ad.post('/quan-tri/cai-dat',dict(CFG,mail_mode='off')); vk=add('Sup 2','sup2','sup',['Hall 2'])
bao=add('Trần Quốc Bảo','bao','head_hall',['Hall 1']); hvk=add('Head 2','head2','head_hall',['Hall 2']); add('X','x','sup',[],expect=False); son=add('Võ Thanh Sơn','son','head_maint')
t=ad.get('/quan-tri/tai-khoan').text; ok('Còn thiếu' not in t,'missing list')
# cấu hình mail
cfg=CFG
ad.post('/quan-tri/cai-dat',cfg); r=ad.post('/quan-tri/thu-mail',{'to':'a@b.vn'},src='/quan-tri/cai-dat'); ok('Client secret sai' in r.text,'bad secret msg')
r=ad.post('/quan-tri/cai-dat',dict(cfg,graph_secret='bi-mat')); ok('bi-mat' not in r.text,'secret hidden')
r=ad.post('/quan-tri/cai-dat',dict(cfg,graph_secret='')); r=ad.post('/quan-tri/thu-mail',{'to':'a@b.vn'},src='/quan-tri/cai-dat'); ok('đã nhận mail thử' in r.text,'test mail; blank keeps secret')
r=ad.post('/quan-tri/cai-dat',dict(cfg,halls='Hall 2: MOLD')); ok(r.status_code==422 and 'Hall 1' in r.text,'cannot drop used hall')
GOT.clear()
def mails(k,sec=6):
    t=time.time()
    while len(GOT)<k and time.time()-t<sec: time.sleep(.1)
    time.sleep(.3); g=sorted(GOT); GOT.clear(); return g
# lỗi nhập
for q,want in (('1.000','dễ hiểu nhầm'),('0','lớn hơn 0'),('-3','lớn hơn 0'),('abc','lớn hơn 0'),('','Qty need to order')):
    r=hung.post('/phieu/moi',form(key(hung),rows=[('0','1','a',q,'PC','')]),headers=X); ok(r.status_code==422 and want in ' '.join(r.json()['errors']),'qty '+q)
r=hung.post('/phieu/moi',form(key(hung),day='x'),headers=X); ok(r.status_code==422 and 'chọn Date' in r.json()['errors'][0],'bad date')
r=hung.post('/phieu/moi',form(key(hung),hall='Hall 2|MOLD'),headers=X); ok(r.status_code==422,'other hall blocked')
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','A1','a','1','PC',''),('1','a1','b','1','PC','')]),headers=X); ok('đã có ở dòng 1' in ' '.join(r.json()['errors']),'dup code')
r=hung.post('/phieu/moi',form(key(hung)),headers=X,files=[('photo_0',('x.jpg',b'khong phai anh','image/jpeg'))]); ok(r.status_code==422 and 'không đọc được ảnh' in r.text.encode().decode('unicode_escape',errors='ignore') or r.status_code==422,'bad photo')
def img(mode='RGB',size=(2400,1200),fmt='JPEG',exif=False):
    b=io.BytesIO(); im=Image.new(mode,size); kw={}
    if exif: e=Image.Exif(); e[274]=6; e[34853]={1:'N',2:(10.0,1.0,1.0)}; kw['exif']=e
    im.save(b,fmt,**kw); return b.getvalue()
k=key(hung); rows=[('0','10023451','Vòng bi 6308-2RS','4','PC','<b>Hai đầu trục</b>'),('1','0010030994','=Mỡ','1,50','L','')]
fs=[('photo_0',('a.jpg',img(exif=True),'image/jpeg')),('photo_0',('b.png',img('RGBA',(50,50),'PNG'),'image/png')),('photo_1',('c.jpg',img('CMYK',(60,60)),'image/jpeg'))]
r=hung.post('/phieu/moi',form(k,rows=rows),headers=X,files=fs); ok(r.status_code==200,'create '+r.text)
r2=hung.post('/phieu/moi',form(k,rows=rows),headers=X,files=fs); ok(r2.json()['url']==r.json()['url'],'double submit'); P=r.json()['url']
ok(len(os.listdir(D+'/photos'))==3,'no orphan photos')
g=mails(1); ok([x[0] for x in g]==['mai@congty.vn'],'mail wh '+str(g)[:200]); ok('&lt;b&gt;' in g[0][2] and 'http://10.0.0.5:8080'+P in g[0][2] and 'và 1 vật tư khác' in g[0][1] and '2 ảnh trong phiếu' in g[0][2],'mail body escaped')
im=Image.open(io.BytesIO(hung.get('/anh/1').content)); ok(im.size==(800,1600) and not im.getexif(),'photo rotated, stripped '+str(im.size))
ok(vk.get('/anh/1').status_code==403 and vk.get(P).status_code==403,'other hall no access'); ok('dang-nhap' in C().get('/anh/1').url,'anon photo')
def ver(c): return re.search(r'name="version" value="(\d+)"',c.get(P).text)
def do(c,action,comment='',v=None):
    v=v or (ver(c) or [0,'1'])[1]; return c.post(P+'/xu-ly',dict(action=action,comment=comment,version=v),src=P)
ok('vừa được xử lý' in do(bao,'approve',v='1').text,'out of turn'); ok('vừa được xử lý' in do(hung,'approve',v='1').text,'requester cannot')
ok('Đã duyệt' in do(mai,'approve').text,'wh approve'); g=mails(2); ok([x[0] for x in g]==['long@congty.vn','tai@congty.vn'],'both shifts mailed')
v=ver(long_)[1]
rs=[]; csrf=[c.csrf(P) for c in (long_,tai)]
ths=[threading.Thread(target=lambda c=c,x=x: rs.append(c.s.post(U+P+'/xu-ly',data=dict(action='approve',version=v,csrf=x)).text)) for c,x in zip((long_,tai),csrf)]
[t.start() for t in ths];[t.join() for t in ths]
ok(sum('Đã duyệt. ' in x for x in rs)==1 and sum('vừa được xử lý' in x for x in rs)==1,'two sups at once'); g=mails(1); ok([x[0] for x in g]==['bao@congty.vn'],'one mail to head')
do(bao,'approve'); mails(1)
ok('Ghi lý do' in do(son,'return').text,'reason needed'); do(son,'return','Xem lại số lượng'); g=mails(1); ok(g[0][0]=='bao@congty.vn' and '[Trả về]' in g[0][1] and 'Xem lại số lượng' in g[0][2],'HoM -> HoH')
do(bao,'return','Hỏi Sup'); g=mails(2); ok([x[0] for x in g]==['long@congty.vn','tai@congty.vn'],'HoH -> 2 sup')
do(tai,'return','Hỏi kho'); ok(mails(1)[0][0]=='mai@congty.vn','sup->wh'); do(mai,'return','Còn 2 cái trong kho'); g=mails(1); ok(g[0][0]=='hung@congty.vn' and 'sửa' in g[0][2],'wh->requester')
ok(long_.get(P+'/sua').status_code==403,'only requester edits')
e=hung.get(P+'/sua').text; keep=re.findall(r'name="keep_0" value="(\d+)"',e); ok(len(keep)==2,'photos kept')
d=form('',rows=[('0','10023451','Vòng bi 6308-2RS','2','PC','Hai đầu trục')])+[('keep_0',keep[0]),('version',ver(hung) and re.search(r'name="version" value="(\d+)"',e)[1] or '')]
r=hung.post(P+'/sua',d,headers=X); ok(r.status_code==200,'resubmit '+r.text); g=mails(1); ok('4 PC → 2 PC' in g[0][2] and 'bỏ 0010030994' in g[0][2] and 'bỏ 1 ảnh' in g[0][2],'diff in mail')
ok(len(os.listdir(D+'/photos'))==1,'removed photos deleted')
ok(ad.post('/quan-tri/tai-khoan/3',dict(full_name='Lê Thị Mai',username='mai',role='warehouse',email='mai@congty.vn')).status_code==422,'cannot lock last approver')
FAIL['on']=True; do(mai,'approve'); time.sleep(1.5); t=ad.get('/quan-tri/mail').text; ok('Mail.Send' in t and 'Thử lại lúc' in t,'mail failure retried')
FAIL['on']=False; ids=re.findall(r'name="id" value="(\d+)"',t); ad.post('/quan-tri/mail/gui-lai',[('id',i) for i in ids],src='/quan-tri/mail'); ok(len(mails(2))==2,'resend')
do(long_,'approve'); do(bao,'approve'); mails(2); r=do(son,'approve','Duyệt'); ok('Đã duyệt xong toàn bộ' in r.text,'done'); g=mails(2); ok([x[0] for x in g]==['hung@congty.vn','mai@congty.vn'],'done mails')
ok('hủy' not in son.get(P).text.lower().split('lịch sử')[0],'closed'); 0
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','0010030994','=1+1','1,5','L','')]),headers=X); P2=P; P=r.json()['url']; mails(1)
wb=load_workbook(io.BytesIO(ad.get('/phieu/xuat-excel?loc=tat-ca').content)).active; ok(wb['D3'].value=='0010030994' and wb['E3'].value=='=1+1' and wb['E3'].data_type!='f' and [c.value for c in wb[1]][1:13]==['Date','Area','SAP','Description','Part No','Supplier','Qty need to order','Order type','Reorder point','Min lot size','Unit','Note'],'excel text'); ok(wb['H3'].value==1.5,'excel num'); 0
ok('VT-2026-0002' in mai.get('/phieu').text and 'VT-2026-0001' not in mai.get('/phieu').text,'queue'); ok('VT-2026' not in hvk.get('/phieu?loc=tat-ca').text,'scope list')
ok('10030994' in mai.get('/phieu?loc=tat-ca&q=10030994').text,'search'); ok('Không có phiếu nào khớp' in mai.get('/phieu?loc=tat-ca&q=%25').text,'search %')
r=hung.post(P+'/xu-ly',dict(action='cancel',version='1',comment=''),src=P); ok('Không hủy được' in r.text,'cannot cancel in approval'); do(ad,'cancel','thử'); ok('Phiếu đã hủy' in ad.get(P).text,'admin cancel')
ok(hung.s.post(U+P+'/xu-ly',data=dict(action='cancel',version='1')).status_code==400,'csrf'); ok(hung.get('/quan-tri/tai-khoan').status_code==403,'admin only')
c=C(); 
for _ in range(9): r=c.post('/dang-nhap',dict(username='son',password='sai'))
ok('Sai quá nhiều' in r.text,'rate'); c=C(); r=c.post('/dang-nhap',dict(username='bao',password='matkhaumoi1',next='//evil.com')); ok(r.url.startswith(U),'open redirect')
c=C(); r=c.get(P2); r=c.post('/dang-nhap',dict(username='bao',password='matkhaumoi1',next=P2)); ok(r.url==U+P2,'mail link returns to request')
ok(os.path.exists(D+'/backup') and len(os.listdir(D+'/backup'))==1,'backup')

# ---- Kho lập phiếu: đi thẳng Sup, trả về thì về đúng người lập
GOT.clear(); r=mai.post('/phieu/moi',form(key(mai),purpose='Kho tu lap'),headers=X); ok(r.status_code==200,'kho lap '+r.text); P=r.json()['url']
g=mails(2); ok([x[0] for x in g]==['long@congty.vn','tai@congty.vn'],'kho -> 2 sup'); ok('Kho tự lập phiếu' in mai.get(P).text and 'Trả về Nhân viên yêu cầu' in long_.get(P).text,'skip cell')
ok('vừa được xử lý' in do(mai,'approve',v='1').text,'kho khong tu duyet'); do(long_,'return','Thiếu mã máy'); g=mails(1); ok(g[0][0]=='mai@congty.vn' and '(Sup)' in g[0][2],'sup->kho lap')
ok('Sup trả về: Thiếu' in mai.get('/phieu').text and 'Kho tu lap' in mai.get('/phieu').text and mai.get(P+'/sua').status_code==200,'kho sua'); 
v=re.search(r'name="version" value="(\d+)"',mai.get(P+'/sua').text)[1]; r=mai.post(P+'/sua',form('',purpose='Kho tu lap')+[('version',v)],headers=X); ok(r.status_code==200 and len(mails(2))==2,'kho gui lai')
# ---- Excel phiếu
from openpyxl import Workbook, load_workbook as lw
import datetime as dt
def up(c,u,data,src,name='f.xlsx',**kw): return c.s.post(U+u,data=dict(csrf=c.csrf(src)),files={'file':(name,data)},**kw)
wb=lw(io.BytesIO(hung.get('/phieu/mau-excel').content)); ws=wb.active; ok([c.value for c in ws[1]]==['Date','Area','SAP','Description','Part No','Supplier','Qty need to order','Order type','Reorder point','Min lot size','Unit','Note'],'template')
def sv(wb): b=io.BytesIO(); wb.save(b); return b.getvalue()
r=up(hung,'/phieu/doc-excel',sv(wb),'/phieu/moi',headers=X); ok(r.status_code==422 and 'chưa có dòng' in r.json()['errors'][0],'empty tpl')
for row,v in ((2,(dt.date(2027,1,5),'toolroom','0010023451','Vòng bi','6308','SKF',1000,'PD',5,2.5,'PC','x')),(3,('06/01/2027','XX',10017820,'Phớt',None,None,1.125,None,0,None,'KG',None)),(5,(None,None,'A-1',None,None,None,'1.000'))):
    for c,x in enumerate(v,1): ws.cell(row,c,x)
j=up(hung,'/phieu/doc-excel',sv(wb),'/phieu/moi',headers=X).json(); it=j['items']; ok(len(it)==3 and {k:it[0][k] for k in ('day','place','sap','part','supplier','qty','otype','rop','mls','unit')}==dict(day='2027-01-05',place='Hall 1|TOOLROOM',sap='0010023451',part='6308',supplier='SKF',qty='1000',otype='PD',rop='5',mls='2,5',unit='PC'),str(j))
ok((it[1]['day'],it[1]['qty'],it[1]['rop'],it[1]['place'])==('2027-01-06','1,1250','0','') and 'Dòng 3: Area “XX”' in j['notes'][0] and it[2]['qty']=='1.000',str(j))
P_KHO=P
# 12 trường lưu và hiện đủ, sửa thì ghi lại thay đổi
E12=dict(part='6308-2RS',supplier='SKF Vietnam',otype='PD',rop='5',mls='2,5'); r=hung.post('/phieu/moi',form(key(hung),rows=[('0','F-12','Bi','4','PC','ghi chú')],extra=E12),headers=X); ok(r.status_code==200,'12 fields '+r.text); PF=r.json()['url']; g=mails(1); ok('SKF Vietnam' in g[0][2] and '6308-2RS' in g[0][2],'mail fields')
t=mai.get(PF).text; ok(all(x in t for x in ('SKF Vietnam','6308-2RS','>PD<','>2,5<','29/12/2026','Reorder point','Min lot size')),'detail fields'); ok('F-12' in mai.get('/phieu?loc=tat-ca&q=skf').text,'search supplier')
j=hung.get('/api/vat-tu?ma=F-12').json(); ok((j['part'],j['supplier'],j['otype'],j['rop'],j['mls'])==('6308-2RS','SKF Vietnam','PD','5','2,5'),'remember '+str(j))
ok('Reorder point: ' in hung.post('/phieu/moi',form(key(hung),extra=dict(rop='abc')),headers=X).json()['errors'][0],'bad reorder')
two=form(key(hung),rows=[('0','A1','a','1','PC',''),('1','A1','a','2','PC','')]); two=[('place_1','Hall 1|VK') if k=='place_1' else (k,v) for k,v in two]; r=hung.post('/phieu/moi',two,headers=X); ok(r.status_code==200 and 'KS, VK' in hung.get(r.json()['url']).text,'same SAP in two areas'); mails(1)
ad.post('/quan-tri/tai-khoan/moi',[('full_name','Kho Hai'),('username','kho9'),('role','warehouse'),('email','k9@congty.vn')]) if 0 else 0
mix=[('place_1','Hall 2|MOLD') if k=='place_1' else (k,v) for k,v in form(key(mai),rows=[('0','A1','a','1','PC',''),('1','A2','a','2','PC','')])]; ok('một hall' in ' '.join(mai.post('/phieu/moi',mix,headers=X).json()['errors']),'one hall per request')
P=PF; do(mai,'return','sửa supplier'); mails(1); v=re.search(r'name="version" value="(\d+)"',hung.get(PF+'/sua').text)[1]; r=hung.post(PF+'/sua',form('',rows=[('0','F-12','Bi','4','PC','ghi chú')],extra=dict(E12,supplier='NSK'))+[('version',v)],headers=X); ok(r.status_code==200 and 'Supplier SKF Vietnam → NSK' in mails(1)[0][2],'field diff'); P=P_KHO
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','U1','a','1','thùng','')]),headers=X); ok(r.status_code==422 and 'PC, PAK, M, L, ROL, CAR' in r.json()['errors'][0],'unit list'); ok(re.findall(r'<option >(\w+)</option>',hung.get('/phieu/moi').text)[:6]==['PC','PAK','M','L','ROL','CAR'],'unit select')
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','10017820','a','1,1250','L','')]),headers=X); ok(r.status_code==200,'1,1250'); ok('>1,125<' in hung.get(r.json()['url']).text,'shown'); mails(1)
ok(up(hung,'/phieu/doc-excel',b'abc','/phieu/moi',headers=X).status_code==422,'broken xlsx'); ok(up(bao,'/phieu/doc-excel',sv(wb),'/phieu',headers=X).status_code==403 and bao.get('/phieu/moi').status_code==403,'head cannot create')
# ---- Danh sách nhân viên: đúng 5 cột người dùng yêu cầu
def staff(rows,head=('ID','Họ và tên','Chức vụ','Level','Vai trò','Email')):
    w=Workbook(); s=w.active; s.append(head); [s.append(x) for x in rows]; return sv(w)
I='/quan-tri/tai-khoan/nhap-excel'
wb=lw(io.BytesIO(ad.get('/quan-tri/tai-khoan/mau-excel').content)); ok([c.value for c in wb.active[1]]==['ID','Họ và tên','Chức vụ','Level','Vai trò','Email','Hall'] and any(d.formula1=='"Hall 1,Hall 2,Cả 2"' for d in wb.active.data_validations.dataValidation),'staff tpl 2 halls')
r=up(ad,I,staff([(1,'A','','','Sếp',''),(1,'','','','Nhân viên kho','x'),('a b','C','',15,'Head hall 3','')]),I); ok(r.status_code==422 and all(t in r.text for t in ('Dòng 2','Sếp','ID 1 đã có ở dòng 2','thiếu họ và tên','Hall 3 chưa có','level “15” không có')),'staff errors')
ONE=dict(CFG,graph_secret='',halls='Hall 1: KS, VK, TOOLROOM\nHall 2:'); ad.post('/quan-tri/cai-dat',ONE); ok('MOLD' not in mai.get('/phieu/moi').text,'hall 2 not in use yet')   # 5 cột, mới dùng Hall 1
f=staff([(1001,'Trần <i>A</i>','Kỹ thuật viên',9,'Nhân viên yêu cầu'),('nv02','Kho Hai','Thủ kho','12','nhân viên kho'),('SUP3','Sup Ba','Giám sát ca 1',14,'Sup hall 1'),('long','Phạm Đức Long','Giám sát ca 2',16.0,'Sup')],head=('ID','Họ và tên','Chức vụ','Level','Vai trò'))
r=up(ad,I,f,I); ok('3 tài khoản mới, 1 tài khoản thay đổi' in r.text and 'Kho Hai, Sup Ba' in r.text and '&lt;i&gt;' in r.text,'preview'); ok('1001' not in ad.get('/quan-tri/tai-khoan').text,'preview saves nothing')
import html
rows=html.unescape(re.search(r'name="rows" value="([^"]*)"',r.text)[1]); r=ad.post(I,dict(rows=rows)); ok('Đã tạo 3 tài khoản' in r.text,'import '+r.text[-500:])
b=__import__('base64').b64decode(re.search(r'base64,([^"]+)"',r.text)[1]); pw={x[0].value:x[2].value for x in lw(io.BytesIO(b)).active.iter_rows(min_row=2)}; ok(set(pw)=={'1001','nv02','SUP3'},'pw sheet '+str(pw))
c=C(); c.post('/dang-nhap',dict(username='1001',password=pw['1001'])); ok('lần đăng nhập đầu' in c.get('/').text,'imported login'); c.post('/doi-mat-khau',dict(current=pw['1001'],password='matkhaumoi1',password2='matkhaumoi1')); ok('Tạo phiếu' in c.get('/phieu').text,'in')
ok('Giám sát ca 2' in ad.get('/quan-tri/tai-khoan').text and 'l' and long_.get('/phieu').status_code==200,'update keeps session'); t=sqlite3.connect(D+'/vattu.db').execute("select email,halls from users where username='long'").fetchone(); ok(t==('long@congty.vn','|Hall 1|'),'keeps mail')
ok('giữ nguyên' in up(ad,I,f,I).text and '0 tài khoản mới, 0 tài khoản thay đổi, 4' in up(ad,I,f,I).text,'idempotent')
r=up(ad,I,staff([('bao','Bảo','','','Nhân viên yêu cầu','')]),I); ok(up(hung,I,f,'/phieu').status_code==403,'admin only import')
ok(ad.post(I,dict(rows='[{"username":"zz","full_name":"Z","role":"Quản trị"}]')).status_code==422,'no admin via import'); ok(ad.post(I,dict(rows='x')).status_code==422,'bad rows')
do(long_,'approve'); rows=json.dumps([dict(username='bao',full_name='Bảo',role='Nhân viên yêu cầu',line=2)]); r=ad.post(I,dict(rows=rows)); ok(r.status_code==409 and 'Chưa có gì được lưu' in r.text and bao.get(P).text.count('Bạn duyệt phiếu này')==1,'stuck guard')
big=staff([(f'B{i}',f'Người {i}','','','Nhân viên yêu cầu') for i in range(500)],head=('ID','Họ và tên','Chức vụ','Level','Vai trò')); r=up(ad,I,big,I); rows=html.unescape(re.search(r'name="rows" value="([^"]*)"',r.text)[1]); t0=time.time(); r=ad.post(I,dict(rows=rows)); ok('Đã tạo 500' in r.text,'500'); print('500 people',round(time.time()-t0,1),'s'); ad.post('/quan-tri/cai-dat',dict(CFG,graph_secret=''))
ok(sqlite3.connect(D+'/vattu.db').execute("select distinct halls from users where username like 'B%' and username<>'bao'").fetchall()[0]==('|Hall 1|',),'default hall')

# ==== 7 nâng cấp ====
sys.path.insert(0,A); DB=lambda q,*a: (lambda c:(c.execute(q,a).fetchall(),c.commit(),c.close())[0])(sqlite3.connect(D+'/vattu.db',timeout=10))
def wake(): ad.post('/quan-tri/cai-dat',dict(CFG,graph_secret=''))        # lưu cài đặt đánh thức việc chạy nền
def new(c,**k): r=c.post('/phieu/moi',form(key(c),**k),headers=X); ok(r.status_code==200,'new '+r.text); return r.json()['url']
DB("update requests set last_remind='2099-01-01'")   # bỏ qua phiếu cũ
time.sleep(.5); GOT.clear()
# -- 1. Duyệt thay
today=dt.date.today(); iso=lambda n:(today+dt.timedelta(n)).isoformat()
uid=dict(DB('select username,id from users'))
ok(hung.get('/duyet-thay').status_code==403 and mai.get('/duyet-thay').status_code==403,'delegation roles')
for bad in (dict(to_id=uid['mai'],start=iso(0),end=iso(2)),dict(to_id=uid['bao'],start=iso(0),end=iso(2)),dict(to_id=uid['long'],start=iso(2),end=iso(1)),dict(to_id=uid['long'],start='x',end='')): ok(bao.post('/duyet-thay',bad).status_code==422,'bad delegation '+str(bad))
P=new(hung,purpose='Thử duyệt thay'); mails(1); do(mai,'approve'); mails(2); do(tai,'approve'); ok(mails(1)[0][0]=='bao@congty.vn','before delegation')
r=bao.post('/duyet-thay',dict(to_id=uid['long'],from_id=uid['son'],start=iso(0),end=iso(2))); ok('sẽ duyệt thay' in r.text,'delegate'); g=mails(2)
ok([x[0] for x in g]==['long@congty.vn']*2 and any('nhờ anh/chị duyệt' in x[1] for x in g) and any('phiếu đang chờ, thay' in x[1] and 'Thử duyệt thay' in x[2] for x in g),'delegate mails '+str([x[:2] for x in g]))
ok(DB('select from_id from delegations')==[(uid['bao'],)],'cannot delegate for others')
ok(bao.post('/duyet-thay',dict(to_id=uid['tai'],start=iso(1),end=iso(5))).status_code==422,'overlap')
ok('Phạm Đức Long (thay Trần Quốc Bảo)' in long_.get(P).text and 'Bạn duyệt phiếu này' in long_.get(P).text and 'Thử duyệt thay' in long_.get('/phieu').text,'delegate sees')
ok('Bạn duyệt phiếu này' in bao.get(P).text and 'Bạn duyệt phiếu này' not in tai.get(P).text,'owner still can, others cannot')
ok('Đã duyệt' in do(long_,'approve').text,'delegate approves'); mails(1); t=hung.get(P).text; ok('duyệt thay Trần Quốc Bảo' in t and 'Phạm Đức Long (thay Trần Quốc Bảo)' in t,'history')
P=new(hung,purpose='Gửi thẳng người thay'); mails(1); do(mai,'approve'); mails(2); do(tai,'approve'); g=mails(1); ok(g[0][0]=='long@congty.vn' and 'đang duyệt thay Trần Quốc Bảo' in g[0][2],'mail to delegate only')
ok(tai.post('/duyet-thay/1/ket-thuc',{},src='/duyet-thay').status_code==403,'end by others'); ok('Đã kết thúc' in bao.post('/duyet-thay/1/ket-thuc',{},src='/duyet-thay').text,'end'); ok('Bạn duyệt phiếu này' not in long_.get(P).text and 'vừa được xử lý' in do(long_,'approve',v='3').text,'no longer')
ad.post('/duyet-thay',dict(from_id=uid['son'],to_id=uid['bao'],start=iso(3),end=iso(4))); mails(1); ok('Sắp tới' in ad.get('/duyet-thay').text and len(DB('select 1 from delegations where notified=0'))==1,'future one')
do(bao,'return','x'); mails(2); ok('Bạn duyệt phiếu này' in long_.get(P).text,'self'); GOT.clear()
# -- 2. Nhắc duyệt
DB("update requests set stage_since=datetime('now','+7 hours','-5 hours'),last_remind='' where id=?",int(P.split('/')[-1])); wake(); g=mails(2); ok([x[0] for x in g]==['long@congty.vn','tai@congty.vn'] and '[Nhắc duyệt] 1 phiếu' in g[0][1],'remind urgent after 4h '+str([x[:2] for x in g]))
wake(); ok(mails(1,2)==[],'not again at once'); ad.post('/quan-tri/cai-dat',dict(CFG,graph_secret='',remind_from='0',remind_to='0')); DB("update requests set last_remind='' where id=?",int(P.split('/')[-1])); ad.post('/quan-tri/cai-dat',dict(CFG,graph_secret='',remind_from='0',remind_to='0')); ok(mails(1,2)==[],'quiet hours')
DB("update requests set urgent=0 where id=?",int(P.split('/')[-1])); wake(); ok(mails(1,2)==[],'normal waits 24h'); ok(ad.post('/quan-tri/cai-dat',dict(CFG,remind_normal='abc')).status_code==422,'bad hours')
do(tai,'approve'); mails(1); do(bao,'approve'); mails(1); do(son,'approve'); mails(2)
# -- 3. Theo dõi đặt hàng
ok('<span class="txt">Đặt hàng</span><b class="count">' in mai.get('/phieu').text and 'Cập nhật đặt hàng' in mai.get(P).text and 'Cập nhật đặt hàng' not in bao.get(P).text and 'Chờ đặt hàng' in hung.get(P).text,'track ui')
it=[x[0] for x in DB('select id from items where request_id=?',int(P.split('/')[-1]))]
def tr(c,items=it,**k): return c.post(P+'/xu-ly',[('action','track'),('version',(ver(mai) or [0,'0'])[1])]+[('item',i) for i in items]+list(k.items()),src=P)
ok('vừa được cập nhật' in tr(bao,state='ordered').text,'only warehouse'); ok('Chọn ít nhất' in tr(mai,[],state='ordered').text and 'lý do không đặt' in tr(mai,state='dropped').text and 'Chọn lại' in tr(mai,[1],state='ordered').text,'track checks')
ok('Đang gửi mail' in tr(mai,state='ordered',po='4500012345',eta='2027-01-08').text,'ordered'); g=mails(1); ok(g[0][0]=='hung@congty.vn' and '[Đã đặt hàng]' in g[0][1] and '4500012345' in g[0][2] and '08/01/2027' in g[0][2],'ordered mail')
ok('4500012345' in hung.get(P).text and 'Đã đặt hàng' in hung.get('/phieu?loc=dang-mua').text,'visible'); tr(mai,state='arrived'); ok('[Hàng đã về]' in mails(1)[0][1],'arrived mail'); tr(mai,state='delivered'); ok(mails(1,2)==[],'no mail when handed over')
ok('Đã giao đủ' in hung.get('/phieu?loc=xong').text and P not in hung.get('/phieu?loc=dang-mua').text,'finished'); c=[x.value for x in lw(io.BytesIO(ad.get('/phieu/xuat-excel?loc=xong').content)).active[2]]; ok(c[-3:-1]==['Đã giao','4500012345'],'export track '+str(c))
# -- 5. Cảnh báo trùng (chưa có danh mục)
A1=new(hung,rows=[('0','DUP-1','Van','3','PC','')]); mails(1); j=mai.get('/api/vat-tu?ma=dup-1',headers=X).json(); ok(len(j['dup'])==1 and 'chờ Nhân viên kho' in j['dup'][0] and j['unknown'] is False and j['name']=='Van','dup '+str(j)); ok(hung.get(f"/api/vat-tu?ma=DUP-1&tru={A1.split('/')[-1]}").json()['dup']==[],'not itself')
A2=new(mai,rows=[('0','DUP-1','Van','1','PC','')]); mails(2); ok('Đang đặt ở' in long_.get(A2).text and A1 in long_.get(A2).text,'approver sees dup')
ok([m['code'] for m in hung.get('/api/tim-vat-tu?q=van').json()]==['DUP-1'],'search history'); ok(hung.get('/api/tim-vat-tu?q=v').json()==[],'short q')
# -- 4 + 6. Danh mục, tồn kho từ Excel LX02
def book(rows): w=Workbook(); [w.active.append(x) for x in rows]; return sv(w)
L=['Material','Plant','Storage Bin','Material Description','Available Stock','Base Unit of Measure']
IM='/vat-tu/nhap-excel'; ok(hung.s.post(U+IM,data=dict(csrf=hung.csrf('/phieu'))).status_code==403,'catalog roles')
r=up(mai,IM,book([L,['10023451','P1','A-01','Vòng bi 6308',10,'PC'],['10023451','P1','A-02','Vòng bi 6308',2.5,'PC'],[10017820,'P1','B-07','Phớt chặn dầu','1.234,500','PC'],['Z1','P1','B','Lạ','1.000','PC']]),'/vat-tu',data=None) if 0 else mai.s.post(U+IM,data=dict(csrf=mai.csrf('/vat-tu'),whole='1'),files={'file':('LX02.xlsx',book([L,['10023451','P1','A-01','Vòng bi 6308',10,'PC'],['10023451','P1','A-02','Vòng bi 6308',2.5,'PC'],[10017820,'P1','B-07','Phớt chặn dầu','1.234,500','PC'],['Z1','P1','B','Lạ','1.000','PC']]))})
ok('Đã cập nhật 2 mã và tồn kho. Bỏ qua 1 dòng' in r.text,'lx02 '+r.text[-300:]); ok(DB("select code,stock,bins,name from materials order by code")==[('10017820',1234.5,'B-07','Phớt chặn dầu'),('10023451',12.5,'A-01, A-02','Vòng bi 6308')],'aggregate')
j=hung.get('/api/vat-tu?ma=10023451').json(); ok(j['stock']=='Tồn 12,5 PC tại A-01, A-02' and not j['unknown'],str(j)); ok([m['code'] for m in hung.get('/api/tim-vat-tu?q=vong bi').json()]==['10023451'] and [m['code'] for m in hung.get('/api/tim-vat-tu?q=PHOT dau').json()]==['10017820'],'accentless search')
r=hung.post('/phieu/moi',form(key(hung),rows=[('7','1002345l','a','1','PC','')]),headers=X); ok(r.status_code==422 and r.json()['unknown']==['7'] and 'không có trong danh mục' in r.json()['errors'][0],'typo blocked')
r=hung.post('/phieu/moi',form(key(hung),rows=[('7','MOI-9','a','1','PC','')])+[('new_7','1')],headers=X); ok(r.status_code==200,'override'); mails(1); ok('Mã không có trong danh mục' in mai.get(r.json()['url']).text,'flagged'); A3=new(hung,rows=[('0','10023451','Vòng bi','2','PC','')]); mails(1); ok('12,5 PC' in mai.get(A3).text and 'A-01, A-02' in mai.get(A3).text,'stock for approver')
r=mai.s.post(U+IM,data=dict(csrf=mai.csrf('/vat-tu'),whole='1'),files={'file':('m.xlsx',book([['Mã SAP','Tên vật tư','Đơn vị'],['NEW1','Dây đai','sợi']]))}); ok(DB("select stock from materials where code in ('NEW1','10023451') order by code")==[(12.5,),(None,)],'names only keeps stock')
# -- 6. Nối app kho
K=dict(CFG,graph_secret='',stock_url='http://127.0.0.1:9911/',stock_user='xem'); ok(ad.post('/quan-tri/cai-dat',K).status_code==422,'needs password')
ad.post('/quan-tri/cai-dat',dict(K,stock_pass='sai')); time.sleep(1); ok('Sai ID hoặc mật khẩu' in mai.get('/vat-tu').text and DB("select stock from materials where code='10023451'")==[(12.5,)],'wrong password keeps data')
r=ad.post('/quan-tri/cai-dat',dict(K,stock_pass='Xem@1234')); ok('Xem@1234' not in r.text,'hidden'); r=mai.post('/vat-tu/dong-bo',{},src='/vat-tu'); ok('Đã lấy tồn kho từ Trung tâm Vật tư: 3 mã' in r.text,'sync '+r.text[-400:])
ok(DB("select code,name,stock,bins,machines from materials order by code")==[('-X9','=Mã lạ',1,'C',''),('10017820','Phớt chặn dầu, 40x62',0,'',''),('10023451','Vòng bi 6308-2RS',12.5,'A-01, A-02','BT-03, BT-04'),('NEW1','Dây đai',None,'','')],str(DB("select code,name,stock,bins,machines from materials order by code")))
KHO['scope']='A'; ok('một phần kho' in mai.post('/vat-tu/dong-bo',{},src='/vat-tu').text,'scoped account'); KHO['scope']=''; KHO['csv']='<html>'; ok('khác mẫu' in mai.post('/vat-tu/dong-bo',{},src='/vat-tu').text and len(DB('select 1 from materials'))==4,'bad csv keeps')
ad.post('/quan-tri/cai-dat',CFG|dict(graph_secret=''))
# -- 7. Báo cáo
ok(hung.get('/bao-cao').status_code==403,'report roles'); t=bao.get('/bao-cao').text; ok('Vật tư được đặt nhiều nhất' in t and 'Nhà cung cấp' in t and 'Head of Maintenance' in t,'report'); ok('Không có phiếu nào' in hvk.get('/bao-cao').text,'report scope'); ok('Không có phiếu nào' in ad.get('/bao-cao?tu=2020-01-01&den=2020-02-01').text and ad.get('/bao-cao?tu=x&hall=y').status_code==200,'report args')
w=lw(io.BytesIO(ad.get('/bao-cao/excel').content)); ok(w.sheetnames==['Vật tư','Máy','Nhà cung cấp','Khu vực','Thời gian duyệt','Theo tháng'] and w['Thời gian duyệt']['A4'].value=='Nhân viên kho' and w['Thời gian duyệt']['B4'].value>=3,'report xlsx')
# ==== Phụ trách Hall 1, Hall 2 hoặc cả 2 ====
ok(ad.get('/quan-tri/tai-khoan/moi').text.count('type="radio" name="halls"')==3,'hall choice'); add('Thiếu hall','noh','warehouse',[],expect=False)
k1=add('Kho Một','kho1','warehouse',['Hall 1']); k2=add('Kho Hai H2','kho2','warehouse',['Hall 2']); hb=add('Người cả hai','ca2','requester'); GOT.clear()
r=hb.post('/phieu/moi',form(key(hb),hall='Hall 2|MOLD',rows=[('0','H2-1','a','1','PC','')])+[('new_0','1')],headers=X); ok(r.status_code==200,'both halls '+r.text); PH=r.json()['url']; g=mails(4); ok('kho2@congty.vn' in [x[0] for x in g] and 'kho1@congty.vn' not in [x[0] for x in g],'mail by hall '+str([x[0] for x in g]))
ok(k1.get(PH).status_code==403 and 'Bạn duyệt phiếu này' in k2.get(PH).text and 'H2-1' not in k1.get('/phieu?loc=tat-ca').text,'view by hall'); ok('MOLD' not in k1.get('/phieu/moi').text and 'KS' not in re.search(r'<select name="place_0".*?</select>',k2.get('/phieu/moi').text)[0],'areas by hall')
t=ad.get('/quan-tri/tai-khoan').text; ok('Cả 2 hall' in t,'shown'); H7=('ID','Họ và tên','Chức vụ','Level','Vai trò','Email','Hall')
r=up(ad,I,staff([('H1','A','','','Sup','a@b.vn','Cả 2'),('H2','B','','','Head hall 2','b@b.vn',''),('H3','C','','','Nhân viên kho','c@b.vn','Hall 1'),('H4','D','','','Sup','d@b.vn','')],head=H7),I); ok(r.status_code==422 and 'Dòng 5: thiếu Hall' in r.text,'needs hall '+r.text[-600:])
r=up(ad,I,staff([('H1','A','','','Sup','a@b.vn','Cả 2'),('H2','B','','','Head hall 2','b@b.vn',''),('H3','C','','','Nhân viên kho','c@b.vn','Hall 1'),('long','Phạm Đức Long','Giám sát ca 2',16,'Sup','','Cả 2')],head=H7),I); ok('Hall: Hall 1 → <b>Cả 2 hall</b>' in r.text,'preview hall'); rows=html.unescape(re.search(r'name="rows" value="([^"]*)"',r.text)[1]); ad.post(I,dict(rows=rows)); ok(DB("select username,halls from users where username in ('H1','H2','H3','long') order by username")==[('H1',''),('H2','|Hall 2|'),('H3','|Hall 1|'),('long','')],'import halls')
# ==== Chỉ quản trị thấy và mở được Tài khoản, Cài đặt, Mail ====
import importlib; os.environ['VATTU_DATA']=D; rules=[r for r in importlib.import_module('app').app.url_map.iter_rules() if r.rule.startswith('/quan-tri')]; ok(len(rules)>=10,'admin routes')
for who,c in (('nhân viên',hung),('kho',mai),('sup',long_),('head hall',bao),('head bảo trì',son)):
    t=c.get('/vat-tu').text; ok(not any(x in t for x in ('Tài khoản<','Cài đặt<','Mail đã gửi<','/quan-tri/')),who+' menu')
    for r in rules:
        u=re.sub(r'<[^>]+>','1',r.rule)
        for m in r.methods&{'GET','POST'}: x=c.get(u) if m=='GET' else c.post(u,{},src='/doi-mat-khau'); ok(x.status_code==403,f'{who} {m} {u} {x.status_code}')
ok(all(x in ad.get('/vat-tu').text for x in ('Tài khoản<','Cài đặt<','Mail đã gửi<')),'admin menu')
# ==== Xóa tài khoản, nhật ký, online ====
T='/quan-tri/tai-khoan'; uid=dict(DB("select username,id from users where deleted=''"))
x1=add('Người Sắp Xóa','xoa1','requester'); t=ad.get(T).text; row=re.search(r'data-user="%d">(.*?)</td>'%DB("select id from users where username='xoa1'")[0][0],t,re.S)[1]; ok('Đang online' in row and '127.0.0.1' in row,'online'); js=ad.get('/quan-tri/online',headers=X).json(); ok(js[str(DB("select id from users where username='xoa1'")[0][0])]['on'],'online json'); ok(x1.get('/co-mat').status_code==204 and 'dang-nhap' in C().get('/co-mat').url,'heartbeat')
x1.post('/dang-xuat',{},src='/phieu'); i1=DB("select id from users where username='xoa1'")[0][0]; ok(not ad.get('/quan-tri/online').json()[str(i1)]['on'],'offline after logout')
r=ad.post(f'{T}/{i1}/xoa',{},src=T+f'/{i1}'); ok('Đã xóa tài khoản' in r.text and not DB('select 1 from users where id=?',i1),'hard delete unused'); ok(ad.get(f'{T}/{i1}').status_code==404,'gone')
c=C(); c.post('/dang-nhap',dict(username='ca2',password='sai')); r=c.post('/dang-nhap',dict(username='ca2',password='matkhaumoi1')); ok('Phiếu của tôi' in r.text,'ca2 in')
r=ad.post(f"{T}/{uid['ca2']}/xoa",{},src=T); ok('Đã xóa' in r.text and 'dang-nhap' in c.get('/phieu').url,'soft delete kicks out'); ok(DB('select username,role,active from users where id=?',uid['ca2'])==[(f"ca2 đã xóa {uid['ca2']}",'',0)] and 'Người cả hai' in k2.get(PH).text and 'ca2 đã xóa' not in ad.get(T).text,'history kept')
ok('không đúng' in C().post('/dang-nhap',dict(username='ca2',password='matkhaumoi1')).text,'deleted cannot login'); add('ID dùng lại','ca2','requester')
ok(ad.post(f"{T}/{uid['admin']}/xoa",{},src=T).status_code==404 and ad.post(f"{T}/{uid['admin']}/mat-khau",{},src=T).status_code==404,'not self'); r=ad.post(f"{T}/{uid['kho2']}/xoa",{},src=T); ok('Đã xóa' in r.text or 'Chưa xóa được' in r.text,'kho2')
ad.post(f"{T}/{uid['mai']}/xoa",{},src=T); r=ad.post(f"{T}/{DB("select id from users where username='kho2' or username='nv02'")[0][0]}/dang-xuat",{},src=T); ok('khỏi mọi máy' in r.text,'sign out everywhere')
t=ad.get('/quan-tri/nhat-ky').text; ok(all(w in t for w in ('Xóa tài khoản','Người cả hai (ca2)','Đăng nhập sai mật khẩu','Tạo tài khoản')),'log'); t=ad.get(f"/quan-tri/nhat-ky?nguoi={uid['long']}").text; ok('Duyệt phiếu' in t and 'Trả phiếu về' in t and 'Quản Trị</a>' not in t,'log of one'); ok('matkhau' not in ''.join(str(z) for z in DB('select * from activity')) and 'bi-mat' not in ''.join(str(z) for z in DB('select * from activity')),'no secrets in log')
ok('Chưa có hoạt động' in ad.get('/quan-tri/nhat-ky?den=2020-01-01').text and ad.get('/quan-tri/nhat-ky?tu=x&nguoi=y').status_code==200,'log filters'); w=lw(io.BytesIO(ad.get('/quan-tri/nhat-ky?excel=1').content)).active; ok(w['A1'].value=='Thời gian' and w.max_row>50,'log excel')
print('OK',n,'checks'); print(open(LOG,encoding='utf-8',errors='replace').read()[-800:])
p.terminate()
