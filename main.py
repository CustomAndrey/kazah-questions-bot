import os
import json
import time
import math
import re
import unicodedata
import sqlite3
import logging
import urllib.request
import urllib.error
from html import escape

TEAM = {8729026923: 'Del1very', 5390985613: 'Heisenburg', 6861202977: 'Prism',
        8850669367: 'DebugSystem', 6039147139: 'Ruslan Lucin', 7757817058: 'Skinnystar',
        7387488251: 'SenyaPouchOwner', 8498145448: 'Antokolskiy'}
TOKEN = os.environ.get('BOT_TOKEN') or os.environ.get('TELEGRAM_BOT_TOKEN')
os.makedirs('data', exist_ok=True)
db = sqlite3.connect('data/kazah.sqlite3')
db.executescript('''CREATE TABLE IF NOT EXISTS questions(
 id INTEGER PRIMARY KEY, sender INTEGER, recipient INTEGER, body TEXT, answer TEXT,
 status TEXT DEFAULT 'pending');
 CREATE TABLE IF NOT EXISTS states(uid INTEGER PRIMARY KEY, mode TEXT, target INTEGER);
 CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value INTEGER);
 CREATE TABLE IF NOT EXISTS cooldowns(uid INTEGER PRIMARY KEY, until REAL);
 CREATE TABLE IF NOT EXISTS deliveries(qid INTEGER PRIMARY KEY, recipient INTEGER, sent_at REAL);
 CREATE INDEX IF NOT EXISTS deliveries_recipient_time ON deliveries(recipient,sent_at);
 CREATE TABLE IF NOT EXISTS digests(uid INTEGER PRIMARY KEY, message_id INTEGER);''')
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

def api(method, **data):
    req = urllib.request.Request('https://api.telegram.org/bot' + TOKEN + '/' + method,
        json.dumps(data).encode(), {'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            result = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError('Telegram API status ' + str(e.code)) from None
    if not result.get('ok'):
        raise RuntimeError('Telegram rejected request')
    return result['result']

def keyboard(rows):
    return {'inline_keyboard': [[{'text': t, 'callback_data': c} for t, c in row] for row in rows]}

HOME = keyboard([[('✉️ Задать вопрос', 'ask')], [('📂 Вопросы', 'inbox'), ('📤 Мои вопросы', 'mine')], [('ℹ️ Как это работает', 'help')]])
BACK = keyboard([[('🏠 Главное меню', 'home')]])

def send(uid, text, markup=None, silent=False):
    return api('sendMessage', chat_id=uid, text=text, parse_mode='HTML', reply_markup=markup or BACK, disable_notification=silent)

def abusive(text):
    text = unicodedata.normalize('NFKC', text).lower().replace('ё', 'е')
    if re.search(r'\b(?:fuck\w*|shit\w*|bitch\w*|asshole\w*)\b', text):
        return True
    text = text.translate(str.maketrans({'a':'а','c':'с','e':'е','o':'о','p':'р','x':'х','y':'у','0':'о','3':'з','@':'а'}))
    words = re.findall(r'[а-яa-z]+', text)
    # Also catch letters separated by punctuation/spaces (e.g. "д у р а к").
    joined = re.sub(r'(?<![а-яa-z])[а-яa-z](?:[\s\W_]+[а-яa-z](?![а-яa-z])){2,}', lambda m: re.sub(r'[^а-яa-z]', '', m.group()), text)
    words += re.findall(r'[а-яa-z]+', joined)
    pattern = r'^(?:бля(?:д|т|ть|дь|дина).*|сука|суки|суч(?:ка|ки|ара).*|хуй.*|ху[еяию].*|пизд.*|(?:за|вы|по|на|от|под|при|до|пере)?[еe]б(?:а|у|и|л|н|о|е).*|уеб.*|долбоеб.*|еб.*|мудак.*|мудил.*|дебил.*|идиот.*|кретин.*|тупица.*|дурак.*|дура|дураки|мраз.*|тварь|твари|гандон.*|гондон.*|шлюх.*|пидор.*|пидар.*|лох|лошара.*|чмо.*|сволоч.*|ублюд.*|гнида|гниды|fuck.*|shit.*|bitch.*|asshole.*)$'
    if any(re.match(pattern, word) for word in words):
        return True
    compact = re.sub(r'[^а-яa-z]', '', text)
    return any(phrase in compact for phrase in ('ятебяубью', 'тебяубью', 'сдохни', 'убейсебя', 'сдохнитварь', 'пошелнах', 'пошланах', 'идинах'))

def pending_count(uid):
    return db.execute("SELECT count(*) FROM questions WHERE recipient=? AND status='pending'", (uid,)).fetchone()[0]

def refresh_digest(uid, create=False):
    row = db.execute('SELECT message_id FROM digests WHERE uid=?', (uid,)).fetchone()
    if not row and not create:
        return
    count = pending_count(uid)
    text = f'📂 <b>У вас {count} вопросов без ответа</b>\n\nНовые вопросы собраны в папке. Открой её, когда будет удобно.' if count else '✅ <b>Все вопросы разобраны</b>\nНовых вопросов без ответа нет.'
    markup = keyboard([[('📂 Открыть папку', 'inbox')], [('🏠 Главное меню', 'home')]])
    if row:
        try:
            api('editMessageText', chat_id=uid, message_id=row[0], text=text, parse_mode='HTML', reply_markup=markup)
            return
        except RuntimeError:
            # An unchanged or no longer editable card must not create notification spam.
            return
    if create:
        result = send(uid, text, markup, silent=True)
        db.execute('INSERT OR REPLACE INTO digests VALUES(?,?)', (uid, result['message_id']))
        db.commit()

def deliver_question(uid, qid, text):
    recent = db.execute('SELECT count(*) FROM deliveries WHERE recipient=? AND sent_at>?', (uid, time.time() - 3600)).fetchone()[0]
    if recent < 3:
        send(uid, f'📩 <b>Новый вопрос №{qid}</b>\n\n{escape(text)}', keyboard([[('💬 Ответить', f'reply:{qid}')], [('📂 Открыть папку', 'inbox')]]))
        refresh_digest(uid)
    else:
        refresh_digest(uid, create=True)
    db.execute('INSERT INTO deliveries VALUES(?,?,?)', (qid, uid, time.time()))
    db.commit()

def state(uid, mode=None, target=0):
    db.execute('DELETE FROM states WHERE uid=?', (uid,))
    if mode:
        db.execute('INSERT INTO states VALUES(?,?,?)', (uid, mode, target))
    db.commit()

def home(uid):
    state(uid)
    send(uid, '🇰🇿 <b>Kazah — Вопросы</b>\n\nНа связи — твоя команда.\nВыбери участника, задай вопрос и получи ответ здесь.\n\n<b>С чего начнём?</b>', HOME)

def on_cooldown(uid):
    row = db.execute('SELECT until FROM cooldowns WHERE uid=?', (uid,)).fetchone()
    remaining = max(0, math.ceil(row[0] - time.time())) if row else 0
    if remaining:
        minutes, seconds = divmod(remaining, 60)
        send(uid, f'⏳ <b>Подожди немного</b>\n\nВопросы можно отправлять раз в 5 минут.\nДо следующего вопроса: <b>{minutes} мин {seconds:02d} сек</b>.')
    return remaining > 0

def show_question(uid, q):
    name = escape(TEAM.get(q[2], 'Участник'))
    text = f'✉️ <b>Вопрос №{q[0]}</b>\nКому: <b>{name}</b>\n\n{escape(q[3])}'
    if q[4]:
        text += '\n\n💬 <b>Ответ</b>\n' + escape(q[4])
    else:
        text += '\n\n⏳ Ожидает ответа'
    send(uid, text)

def show_inbox(uid, page=0):
    count = pending_count(uid)
    page = min(page, max(0, (count - 1) // 8))
    qs = db.execute("SELECT id,body FROM questions WHERE recipient=? AND status='pending' ORDER BY id LIMIT 8 OFFSET ?", (uid, page * 8)).fetchall()
    rows = [[(f'✉️ №{qid} · ' + ' '.join(body.split())[:38], f'view:{qid}')] for qid, body in qs]
    nav = []
    if page:
        nav.append(('← Назад', f'page:{page-1}'))
    if (page + 1) * 8 < count:
        nav.append(('Далее →', f'page:{page+1}'))
    if nav:
        rows.append(nav)
    rows += [[('🔄 Обновить', f'page:{page}')], [('🏠 Главное меню', 'home')]]
    send(uid, f'📂 <b>Вопросы · {count} без ответа</b>\n\nВыбери вопрос, чтобы прочитать и ответить.' if qs else '✨ <b>Папка пуста</b>\nВопросов без ответа пока нет.', keyboard(rows))

def callback(c):
    uid = c['from']['id']
    api('answerCallbackQuery', callback_query_id=c['id'])
    data = c.get('data', '')
    if data == 'home':
        home(uid)
    elif data == 'ask':
        if on_cooldown(uid):
            return
        state(uid)
        people = list(TEAM.items())
        rows = [[(name, 'to:' + str(i)) for i, name in people[n:n+2]] for n in range(0, len(people), 2)]
        rows.append([('🏠 Главное меню', 'home')])
        send(uid, '👥 <b>Кому зададим вопрос?</b>\n\nВыбери участника команды:', keyboard(rows))
    elif data.startswith('to:'):
        if on_cooldown(uid):
            return
        target = int(data[3:])
        if target not in TEAM:
            return
        state(uid, 'ask', target)
        send(uid, '✍️ <b>Вопрос для ' + escape(TEAM[target]) + '</b>\n\nНапиши вопрос одним текстовым сообщением (до 3000 символов).\nДля отмены нажми «Главное меню».')
    elif data == 'help':
        send(uid, '💡 <b>Как это работает</b>\n\n1. Нажми «Задать вопрос».\n2. Выбери участника по нику.\n3. Напиши вопрос.\n4. Участник нажмёт «Ответить», и ответ придёт тебе.\n\nКаждому участнику нужно сначала нажать /start у бота. После первых 3 вопросов за час новые собираются в папке без отдельных уведомлений. Мат, оскорбления и угрозы запрещены. Вопросы и ответы сохраняются. /cancel — отмена ввода.')
    elif data == 'mine':
        qs = db.execute('SELECT * FROM questions WHERE sender=? AND status != ? ORDER BY id DESC LIMIT 10', (uid, 'failed')).fetchall()
        send(uid, '📤 <b>Мои вопросы</b>\nПоследние 10 вопросов.' if qs else '📤 Здесь появятся твои отправленные вопросы.')
        for q in reversed(qs):
            show_question(uid, q)
    elif data == 'inbox':
        show_inbox(uid)
    elif data.startswith('page:'):
        show_inbox(uid, max(0, int(data[5:])))
    elif data.startswith('view:'):
        qid = int(data[5:])
        q = db.execute('SELECT * FROM questions WHERE id=? AND recipient=?', (qid, uid)).fetchone()
        if not q:
            return
        rows = [[('💬 Ответить', f'reply:{qid}')]] if q[5] == 'pending' else []
        rows += [[('📂 К вопросам', 'inbox')]]
        send(uid, f'📩 <b>Вопрос №{qid}</b>\n\n{escape(q[3])}' + ('\n\n✅ Ответ отправлен' if q[5] == 'answered' else ''), keyboard(rows))
    elif data.startswith('reply:'):
        qid = int(data[6:])
        q = db.execute('SELECT * FROM questions WHERE id=? AND recipient=?', (qid, uid)).fetchone()
        if not q or q[5] != 'pending':
            send(uid, 'Этот вопрос уже закрыт или недоступен.')
            return
        state(uid, 'reply', qid)
        send(uid, f'💬 <b>Ответ на вопрос №{qid}</b>\n\n{escape(q[3])}\n\nНапиши ответ одним текстовым сообщением (до 3000 символов).')

def message(m):
    if m['chat']['type'] != 'private':
        return
    uid = m['from']['id']
    text = m.get('text', '').strip()
    if text.split('@')[0] in ('/start', '/menu', '/cancel'):
        home(uid)
        return
    st = db.execute('SELECT mode,target FROM states WHERE uid=?', (uid,)).fetchone()
    if not st:
        send(uid, 'Выбери действие в меню 👇', HOME)
        return
    if not text or len(text) > 3000:
        send(uid, 'Отправь текст от 1 до 3000 символов. Вложения пока не поддерживаются.')
        return
    if abusive(text):
        send(uid, '🛡 <b>Сообщение не отправлено</b>\n\nВ тексте обнаружены мат, оскорбление или угроза. Переформулируй спокойно и отправь ещё раз.')
        return
    if st[0] == 'ask':
        if on_cooldown(uid):
            return
        cur = db.execute('INSERT INTO questions(sender,recipient,body) VALUES(?,?,?)', (uid, st[1], text))
        qid = cur.lastrowid
        db.commit()
        try:
            deliver_question(st[1], qid, text)
        except RuntimeError:
            db.execute("UPDATE questions SET status='failed' WHERE id=?", (qid,))
            db.commit()
            send(uid, 'Не удалось доставить вопрос. Попроси участника открыть бота и нажать /start, затем попробуй снова. Текст можно отправить ещё раз.')
            return
        db.execute('INSERT OR REPLACE INTO cooldowns VALUES(?,?)', (uid, time.time() + 300))
        db.commit()
        state(uid)
        send(uid, '✅ <b>Вопрос отправлен!</b>\n\nПолучатель: <b>' + escape(TEAM[st[1]]) + '</b>\nОтвет придёт сюда.\n\nСледующий вопрос можно отправить через 5 минут.', HOME)
    elif st[0] == 'reply':
        q = db.execute("SELECT * FROM questions WHERE id=? AND recipient=? AND status='pending'", (st[1], uid)).fetchone()
        if not q:
            home(uid)
            return
        try:
            send(q[1], f'💬 <b>Ответ от {escape(TEAM[uid])}</b>\n\n<b>Твой вопрос №{q[0]}</b>\n{escape(q[3][:600])}\n\n<b>Ответ</b>\n{escape(text)}', HOME)
        except RuntimeError:
            send(uid, 'Не удалось доставить ответ. Попробуй отправить его позже; вопрос остаётся во входящих.')
            return
        db.execute("UPDATE questions SET answer=?,status='answered' WHERE id=?", (text, q[0]))
        db.commit()
        state(uid)
        refresh_digest(uid)
        send(uid, '✅ <b>Ответ доставлен!</b>\nСпасибо, что помог команде.', HOME)

def main():
    if not TOKEN:
        raise SystemExit('Set BOT_TOKEN environment variable')
    api('getMe')
    api('setMyName', name='Kazah - Вопросы')
    api('setMyDescription', description='Вопросы и ответы команды Kazah. Выбери участника, задай вопрос и получи ответ прямо здесь.')
    api('setMyCommands', commands=[{'command':'start','description':'Главное меню'}, {'command':'cancel','description':'Отменить ввод'}])
    api('deleteWebhook', drop_pending_updates=False)
    logging.info('Kazah bot started')
    while True:
        try:
            row = db.execute("SELECT value FROM meta WHERE key='offset'").fetchone()
            updates = api('getUpdates', offset=row[0] if row else 0, timeout=30, allowed_updates=['message','callback_query'])
            for u in updates:
                try:
                    if 'callback_query' in u:
                        callback(u['callback_query'])
                    elif 'message' in u:
                        message(u['message'])
                except Exception:
                    logging.error('Update processing failed; update_id=%s', u['update_id'])
                db.execute("INSERT OR REPLACE INTO meta VALUES('offset',?)", (u['update_id'] + 1,))
                db.commit()
        except Exception:
            logging.error('Polling interrupted; retrying in 5 seconds')
            time.sleep(5)

if __name__ == '__main__':
    main()
