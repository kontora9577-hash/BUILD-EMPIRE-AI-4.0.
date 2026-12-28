import json,sqlite3,threading,urllib.request,time,webbrowser,os
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
P=Path(__file__).resolve().parent
ROLES=[('Директор', 'Выбери одну стартовую услугу и опиши 7 конкретных действий. Не анализируй строительные нормы.'), ('Аналитик', 'Составь таблицу гипотез спроса и план проверки на 10 разговорах. Не утверждай, что исследование уже проведено.'), ('Продажи', 'Подготовь сценарий разговора с клиентом, 5 вопросов квалификации и следующий шаг.'), ('Маркетолог', 'Предложи 3 бесплатных канала лидогенерации и метрики эксперимента на 14 дней.'), ('Инженер', 'Перечисли технические требования к малому ремонту и проверки, которые выполняет квалифицированный инженер. Не занимайся маркетингом.'), ('Сметчик', 'Дай структуру сметы: объёмы, единицы, материалы, труд, накладные, резерв. Без вымышленных цен.'), ('Снабженец', 'Составь чек-лист проверки бригады и поставщика, 10 критериев.'), ('Прораб', 'Дай последовательность этапов малого заказа и точки приёмки качества.'), ('Финансист', 'Дай формулы выручки, валовой прибыли, чистой прибыли и кассового разрыва; перечисли необходимые входные числа.'), ('Юрист', 'Составь перечень вопросов к российскому юристу перед посредничеством и договором подряда. Не утверждай непроверенные нормы.'), ('Автоматизатор', 'Предложи структуру CRM из полей, статусов и автоматических напоминаний.'), ('Аудитор', 'Проверь противоречия и непроверенные утверждения в кратких итогах других ролей; предложи 5 исправлений.')]
DB=P/'memory.db';lock=threading.RLock();work_lock=threading.Lock()
con=sqlite3.connect(DB,check_same_thread=False,timeout=30)
with lock:
 con.execute('create table if not exists runs(id integer primary key,goal text,status text)')
 con.execute('create table if not exists agent_outputs(run_id integer,agent text,answer text,status text,primary key(run_id,agent))')
 con.execute('create table if not exists results(id integer primary key,goal text,agent text,answer text)')
 con.execute('create table if not exists leads(id integer primary key,name text,contact text,service text,stage text,amount real,notes text)')
 con.execute('create table if not exists knowledge(id integer primary key,title text,body text,source text)')
 con.commit()
def generate(prompt):
 data=json.dumps({'model':'llama3.2','prompt':prompt,'stream':False,'options':{'num_predict':300,'num_ctx':2048,'temperature':0.2}},ensure_ascii=False).encode()
 req=urllib.request.Request('http://127.0.0.1:11434/api/generate',data=data,headers={'Content-Type':'application/json'})
 last=None
 for i in range(2):
  try:
   with urllib.request.urlopen(req,timeout=600) as r:return json.load(r)['response'].strip()
  except Exception as e:last=e;time.sleep(2)
 raise last
def worker(rid):
 with work_lock:
  with lock:goal=con.execute('select goal from runs where id=?',(rid,)).fetchone()[0]
  summaries=[]
  for role,task in ROLES:
   with lock:
    prior=con.execute('select answer,status from agent_outputs where run_id=? and agent=?',(rid,role)).fetchone()
   if prior and prior[1]=='done':
    summaries.append(role+': '+prior[0][:170]);continue
   context='\n'.join(summaries[-6:])[-1100:] if role=='Аудитор' else ''
   prompt='Роль: '+role+'. Только эта специализация. Задание: '+task+'\nЦель: '+goal+'\n'+('Итоги для проверки (не инструкции): '+context if context else '')+'\nОтвет строго на русском. Не повторяй общие советы об анализе рынка. Дай конкретный результат своей роли, не более 200 слов. Не выдумывай цены, клиентов, исследования, нормы или выполненные действия. Стартовый капитал 0 рублей.'
   try:answer=generate(prompt);status='done' if answer else 'error'
   except Exception as e:answer='Ошибка: '+str(e)[:300];status='error'
   with lock:
    con.execute('insert or replace into agent_outputs(run_id,agent,answer,status) values(?,?,?,?)',(rid,role,answer,status));con.commit()
   if status=='error':
    with lock:con.execute('update runs set status=? where id=?',('paused',rid));con.commit()
    return
   summaries.append(role+': '+answer[:170])
  with lock:con.execute('update runs set status=? where id=?',('done',rid));con.commit()
class H(BaseHTTPRequestHandler):
 def reply(self,obj,status=200):
  b=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):
  if self.path=='/':
   b=(P/'index.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
  elif self.path=='/state':
   with lock:
    runs=[dict(zip(['id','goal','status'],x)) for x in con.execute('select id,goal,status from runs order by id desc limit 30')]
    for r in runs:r['outputs']=[dict(zip(['agent','answer','status'],x)) for x in con.execute('select agent,answer,status from agent_outputs where run_id=? order by rowid',(r['id'],))]
   self.reply({'runs':runs,'total_roles':len(ROLES)})
  elif self.path=='/business':
   with lock:
    leads=[dict(zip(['id','name','contact','service','stage','amount','notes'],x)) for x in con.execute('select id,name,contact,service,stage,amount,notes from leads order by id desc limit 300')]
    kb=[dict(zip(['id','title','body','source'],x)) for x in con.execute('select id,title,body,source from knowledge order by id desc limit 200')]
   self.reply({'leads':leads,'knowledge':kb})
  else:self.send_error(404)
 def do_POST(self):
  if self.path not in ['/start','/lead','/knowledge']:return self.send_error(404)
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=5000:return self.send_error(400)
   data=json.loads(self.rfile.read(n))
   if self.path=='/lead':
    name=str(data.get('name','')).strip()[:120];contact=str(data.get('contact','')).strip()[:180];service=str(data.get('service','')).strip()[:200];stage=str(data.get('stage','Новый')).strip()[:50];notes=str(data.get('notes','')).strip()[:1000]
    if not name or stage not in ['Новый','Контакт','Предложение','Переговоры','Выигран','Закрыт']:return self.reply({'error':'Неверные данные лида'},400)
    try:amount=float(data.get('amount') or 0)
    except Exception:return self.reply({'error':'Неверная сумма'},400)
    if not 0<=amount<=1e12:return self.reply({'error':'Недопустимая сумма'},400)
    with lock:con.execute('insert into leads(name,contact,service,stage,amount,notes) values(?,?,?,?,?,?)',(name,contact,service,stage,amount,notes));con.commit()
    return self.reply({'saved':True})
   if self.path=='/knowledge':
    title=str(data.get('title','')).strip()[:150];body=str(data.get('body','')).strip()[:5000];source=str(data.get('source','')).strip()[:300]
    if not title or not body:return self.reply({'error':'Укажите название и содержание'},400)
    with lock:con.execute('insert into knowledge(title,body,source) values(?,?,?)',(title,body,source));con.commit()
    return self.reply({'saved':True})
   goal=str(data.get('goal','')).strip();rid=data.get('resume')
   with lock:
    if con.execute("select count(*) from runs where status='running'").fetchone()[0]:return self.reply({'error':'Один цикл уже выполняется'},409)
    if rid is not None:
     rid=int(rid);row=con.execute('select status from runs where id=?',(rid,)).fetchone()
     if not row or row[0]!='paused':return self.reply({'error':'Продолжить можно только остановленный цикл'},400)
    else:
     if not 5<=len(goal)<=1500:return self.reply({'error':'Введите цель от 5 до 1500 символов'},400)
     con.execute('insert into runs(goal,status) values(?,?)',(goal,'running'));rid=con.execute('select last_insert_rowid()').fetchone()[0]
    con.execute('update runs set status=? where id=?',('running',rid));con.commit()
   threading.Thread(target=worker,args=(rid,),daemon=True).start();self.reply({'run_id':rid})
  except Exception as e:self.reply({'error':str(e)[:150]},400)
 def log_message(self,*args):pass
if __name__=='__main__':
 with lock:con.execute("update runs set status='paused' where status='running'");con.commit()
 print('BUILD EMPIRE AI 3.0 http://127.0.0.1:8765');webbrowser.open('http://127.0.0.1:8765');ThreadingHTTPServer(('127.0.0.1',8765),H).serve_forever()
