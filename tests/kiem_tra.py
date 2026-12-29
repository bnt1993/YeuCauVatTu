"""Chạy phần mềm thật, máy chủ Microsoft giả lập, đi hết các luồng."""
import io, json, os, re, sqlite3, subprocess, sys, tempfile, threading, time, urllib.parse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from PIL import Image
from openpyxl import load_workbook
A=str(Path(__file__).resolve().parent.parent); D=tempfile.mkdtemp(); LOG=os.path.join(D,'server.txt')
GOT=[]; FAIL={'on':False}
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_POST(s):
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
p=subprocess.Popen([sys.executable,'app.py'],cwd=A,env=env,stdout=open(LOG,'w'),stderr=subprocess.STDOUT)
U='http://127.0.0.1:8099'
for _ in range(50):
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
def add(name,user,role,halls=(),email=True,expect=True):
    r=ad.post('/quan-tri/tai-khoan/moi',[('full_name',name),('username',user),('role',role),('email',f'{user}@congty.vn' if email else '')]+[('halls',h) for h in halls])
    m=re.findall(r'class="pw">([^<]+)<',r.text)
    if not expect: ok(r.status_code==422,'reject '+user); return
    ok(len(m)==2,'add '+user+r.text[-900:]); c=C(); c.post('/dang-nhap',dict(username=user,password=m[1]))
    ok('lần đăng nhập đầu' in c.get('/').text,'must change'); c.post('/doi-mat-khau',dict(current=m[1],password='matkhaumoi1',password2='matkhaumoi1')); return c
CFG=dict(base_url='http://10.0.0.5:8080',halls='Hall 1: KS, VK, TOOLROOM\nHall 2: MOLD',levels='9, 12, 13, 14, 16',mail_mode='graph',mail_from='vattu@congty.vn',graph_tenant='t',graph_client='c',graph_secret='sai',smtp_security='starttls')
def key(c): return re.search(r'submit_key" value="(\w+)"',c.get('/phieu/moi').text)[1]
X={'X-Requested-With':'fetch'}
def form(k,hall='Hall 1|KS',rows=(('0','10023451','Vòng bi 6308-2RS','4','cái','n'),),**kw):
    d=[('submit_key',k),('place',hall),('machine',kw.get('machine','BT-03')),('purpose',kw.get('purpose','Thay vòng bi <b>băng tải</b>')),('needed_by',kw.get('need','2027-01-05')),('urgent','1')]
    for r in rows: d+=[('row',r[0])]+[(f'{a}_{r[0]}',v) for a,v in zip(('sap','name','qty','unit','note'),r[1:])]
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
for q,want in (('1.000','dễ hiểu nhầm'),('0','lớn hơn 0'),('-3','lớn hơn 0'),('abc','lớn hơn 0'),('','thiếu số lượng')):
    r=hung.post('/phieu/moi',form(key(hung),rows=[('0','1','a',q,'cái','')]),headers=X); ok(r.status_code==422 and want in ' '.join(r.json()['errors']),'qty '+q)
r=hung.post('/phieu/moi',form(key(hung),need='2020-01-01'),headers=X); ok(r.status_code==422,'past date')
r=hung.post('/phieu/moi',form(key(hung),hall='Hall 2|MOLD'),headers=X); ok(r.status_code==422,'other hall blocked')
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','A1','a','1','cái',''),('1','a1','b','1','cái','')]),headers=X); ok('đã có ở dòng 1' in ' '.join(r.json()['errors']),'dup code')
r=hung.post('/phieu/moi',form(key(hung)),headers=X,files=[('photo_0',('x.jpg',b'khong phai anh','image/jpeg'))]); ok(r.status_code==422 and 'không đọc được ảnh' in r.text.encode().decode('unicode_escape',errors='ignore') or r.status_code==422,'bad photo')
def img(mode='RGB',size=(2400,1200),fmt='JPEG',exif=False):
    b=io.BytesIO(); im=Image.new(mode,size); kw={}
    if exif: e=Image.Exif(); e[274]=6; e[34853]={1:'N',2:(10.0,1.0,1.0)}; kw['exif']=e
    im.save(b,fmt,**kw); return b.getvalue()
k=key(hung); rows=[('0','10023451','Vòng bi 6308-2RS','4','cái','Hai đầu trục'),('1','0010030994','=Mỡ','1,50','kg','')]
fs=[('photo_0',('a.jpg',img(exif=True),'image/jpeg')),('photo_0',('b.png',img('RGBA',(50,50),'PNG'),'image/png')),('photo_1',('c.jpg',img('CMYK',(60,60)),'image/jpeg'))]
r=hung.post('/phieu/moi',form(k,rows=rows),headers=X,files=fs); ok(r.status_code==200,'create '+r.text)
r2=hung.post('/phieu/moi',form(k,rows=rows),headers=X,files=fs); ok(r2.json()['url']==r.json()['url'],'double submit'); P=r.json()['url']
ok(len(os.listdir(D+'/photos'))==3,'no orphan photos')
g=mails(1); ok([x[0] for x in g]==['mai@congty.vn'],'mail wh '+str(g)[:200]); ok('&lt;b&gt;' in g[0][2] and 'http://10.0.0.5:8080'+P in g[0][2] and 'BT-03' in g[0][2] and '2 ảnh trong phiếu' in g[0][2],'mail body escaped')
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
d=form('',rows=[('0','10023451','Vòng bi 6308-2RS','2','cái','Hai đầu trục')])+[('keep_0',keep[0]),('version',ver(hung) and re.search(r'name="version" value="(\d+)"',e)[1] or '')]
r=hung.post(P+'/sua',d,headers=X); ok(r.status_code==200,'resubmit '+r.text); g=mails(1); ok('4 cái → 2 cái' in g[0][2] and 'bỏ 0010030994' in g[0][2] and 'bỏ 1 ảnh' in g[0][2],'diff in mail')
ok(len(os.listdir(D+'/photos'))==1,'removed photos deleted')
ok(ad.post('/quan-tri/tai-khoan/3',dict(full_name='Lê Thị Mai',username='mai',role='warehouse',email='mai@congty.vn')).status_code==422,'cannot lock last approver')
FAIL['on']=True; do(mai,'approve'); time.sleep(1.5); t=ad.get('/quan-tri/mail').text; ok('Mail.Send' in t and 'Thử lại lúc' in t,'mail failure retried')
FAIL['on']=False; ids=re.findall(r'name="id" value="(\d+)"',t); ad.post('/quan-tri/mail/gui-lai',[('id',i) for i in ids],src='/quan-tri/mail'); ok(len(mails(2))==2,'resend')
do(long_,'approve'); do(bao,'approve'); mails(2); r=do(son,'approve','Duyệt'); ok('Đã duyệt xong toàn bộ' in r.text,'done'); g=mails(2); ok([x[0] for x in g]==['hung@congty.vn','mai@congty.vn'],'done mails')
ok('hủy' not in son.get(P).text.lower().split('lịch sử')[0],'closed'); 0
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','0010030994','=1+1','1,5','kg','')]),headers=X); P2=P; P=r.json()['url']; mails(1)
wb=load_workbook(io.BytesIO(ad.get('/phieu/xuat-excel?loc=tat-ca').content)).active; ok(wb['E3'].value=='0010030994' and wb['F3'].value=='=1+1' and wb['F3'].data_type!='f','excel text'); ok(wb['G3'].value==1.5,'excel num'); 0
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
v=re.search(r'name="version" value="(\d+)"',mai.get(P+'/sua').text)[1]; r=mai.post(P+'/sua',form('',purpose='Kho tu lap',machine='M9')+[('version',v)],headers=X); ok(r.status_code==200 and len(mails(2))==2,'kho gui lai')
# ---- Excel phiếu
from openpyxl import Workbook, load_workbook as lw
import datetime as dt
def up(c,u,data,src,name='f.xlsx',**kw): return c.s.post(U+u,data=dict(csrf=c.csrf(src)),files={'file':(name,data)},**kw)
wb=lw(io.BytesIO(hung.get('/phieu/mau-excel').content)); ws=wb.active; ok(ws['A9'].value=='Mã SAP','template'); 
def sv(wb): b=io.BytesIO(); wb.save(b); return b.getvalue()
r=up(hung,'/phieu/doc-excel',sv(wb),'/phieu/moi',headers=X); ok(r.status_code==422 and 'chưa có dòng' in r.json()['errors'][0],'empty tpl')
ws['B3']='toolroom';ws['B4']='BT-03';ws['B5']='Thay phớt';ws['B6']=dt.date(2027,1,5);ws['B7']='Có'
for a,v in zip('ABCDE',('0010023451','Vòng bi',1000,'cái','x')): ws[a+'10']=v
for a,v in zip('ABCD',(10017820,'Phớt',1.125,'kg')): ws[a+'11']=v
ws['A13']='A-1';ws['C13']='1.000'
j=up(hung,'/phieu/doc-excel',sv(wb),'/phieu/moi',headers=X).json(); ok(j['head']==dict(area='toolroom',machine='BT-03',purpose='Thay phớt',needed_by='2027-01-05',urgent=True,place='Hall 1|TOOLROOM'),str(j)); ok([(i['sap'],i['qty']) for i in j['items']]==[('0010023451','1000'),('10017820','1,1250'),('A-1','1.000')],str(j))
r=hung.post('/phieu/moi',form(key(hung),rows=[('0','10017820','a','1,1250','kg','')]),headers=X); ok(r.status_code==200,'1,1250'); ok('1,125 kg' in hung.get(r.json()['url']).text,'shown'); mails(1)
ok(up(hung,'/phieu/doc-excel',b'abc','/phieu/moi',headers=X).status_code==422,'broken xlsx'); ok(up(bao,'/phieu/doc-excel',sv(wb),'/phieu',headers=X).status_code==403 and bao.get('/phieu/moi').status_code==403,'head cannot create')
# ---- Danh sách nhân viên: đúng 5 cột người dùng yêu cầu
def staff(rows,head=('ID','Họ và tên','Chức vụ','Level','Vai trò','Email')):
    w=Workbook(); s=w.active; s.append(head); [s.append(x) for x in rows]; return sv(w)
I='/quan-tri/tai-khoan/nhap-excel'
wb=lw(io.BytesIO(ad.get('/quan-tri/tai-khoan/mau-excel').content)); ok([c.value for c in wb.active[1]]==['ID','Họ và tên','Chức vụ','Level','Vai trò','Email','Hall'],'staff tpl 2 halls')
r=up(ad,I,staff([(1,'A','','','Sếp',''),(1,'','','','Nhân viên kho','x'),('a b','C','',15,'Head hall 3','')]),I); ok(r.status_code==422 and all(t in r.text for t in ('Dòng 2','Sếp','ID 1 đã có ở dòng 2','thiếu họ và tên','Hall 3 chưa có','level “15” không có')),'staff errors')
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
big=staff([(f'B{i}',f'Người {i}','','','Nhân viên yêu cầu') for i in range(500)],head=('ID','Họ và tên','Chức vụ','Level','Vai trò')); r=up(ad,I,big,I); rows=html.unescape(re.search(r'name="rows" value="([^"]*)"',r.text)[1]); t0=time.time(); r=ad.post(I,dict(rows=rows)); ok('Đã tạo 500' in r.text,'500'); print('500 people',round(time.time()-t0,1),'s')
print('OK',n,'checks'); print(open(LOG,encoding='utf-8',errors='replace').read()[-800:])
p.terminate()
