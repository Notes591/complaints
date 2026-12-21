# -*- coding: utf-8 -*-
"""📢 نظام الشكاوى (Streamlit) - نفس الشاشة القديمة، بس الداتا على Neon بدل جوجل شيت
نفس القاعدة اللي LamasatDesk بيقرا ويكتب فيها: أي شكوى تتسجل هنا تظهر في لمسات ديسك على طول، والعكس.
حالة بوالص أرامكس بيحدّثها LamasatDesk في الخلفية (كل نص ساعة) - مفيش حسابات أرامكس هنا خالص.
ReturnWarehouse و Order Number: LamasatDesk بيجيبهم من جوجل شيت كل ربع ساعة ويحطهم في Neon.

secrets.toml (في Streamlit Cloud: Settings ← Secrets):
[neon]
host = "ep-xxxx.eu-central-1.aws.neon.tech"
port = 5432
dbname = "lamasat_complaints"
user = "neondb_owner"
password = "..."
"""
import re
import time
from datetime import datetime

import psycopg2
import psycopg2.extras
import streamlit as st

st.set_page_config(page_title="📢 نظام الشكاوى", page_icon="⚠️", layout="wide")

# ====== نفس جداول LamasatDesk (لو مش موجودة بتتعمل) ======
COMP_TABLES = [
    "CREATE TABLE IF NOT EXISTS comp_types(name TEXT PRIMARY KEY, pos INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS complaints(id TEXT PRIMARY KEY, " + ", ".join(f"{c} TEXT DEFAULT ''" for c in (
        "ctype", "notes", "action", "state", "created_at", "updated_at", "restored", "out_awb", "in_awb", "out_status", "out_kind",
        "in_status", "in_kind", "status_at", "attachments", "fstate", "created_by", "updated_by")) + ")",
    "CREATE TABLE IF NOT EXISTS comp_pending(id SERIAL PRIMARY KEY, " + ", ".join(f"{c} TEXT DEFAULT ''" for c in (
        "order_id", "status", "action", "created_at", "state", "updated_at", "usr")) + ")",
    "CREATE TABLE IF NOT EXISTS comp_notifs(id SERIAL PRIMARY KEY, " + ", ".join(f"{c} TEXT DEFAULT ''" for c in (
        "at", "order_id", "ctype", "action", "grp", "usr")) + ", is_read INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS gs_rw(order_id TEXT PRIMARY KEY, " + ", ".join(f"{c} TEXT DEFAULT ''" for c in (
        "invoice", "day", "customer", "amount", "awb", "statement")) + ")",
    "CREATE TABLE IF NOT EXISTS gs_orders(order_id TEXT PRIMARY KEY, delegate TEXT DEFAULT '', raw TEXT DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS comp_meta(k TEXT PRIMARY KEY, v TEXT DEFAULT '')",
]
BY = "Streamlit"
RIYADH_DELEGATE_PREFIXES = ("لمتابعه ارجاع الرياض", "لمتابعه صيانه الرياض", "لمتابعه نواقص الرياض", "لمتابعه استبدال الرياض")
IBAN_TYPE = "طلب رقم الحساب والايبان"
NOTIF_ICON = {"إضافة شكوى جديدة": "➕", "حفظ شكوى": "💾", "أرشفة شكوى": "📦", "حذف شكوى": "🗑️", "نقل للمردودة": "➡️",
              "رجوع للنشطة": "⬅️", "جاهز للمتابعة 2": "🏭", "إضافة معلق أرامكس": "🚚", "تعديل معلق أرامكس": "✏️",
              "أرشفة معلق أرامكس": "📦", "شحنة متأخرة": "📬"}


# ====== الاتصال بـ Neon ======
def _neon_secrets():
    try:
        s = st.secrets["neon"]
        for k in ("host", "dbname", "user", "password"):
            if not str(s.get(k, "")).strip():
                raise KeyError(k)
        return s
    except Exception:  # noqa: BLE001
        st.error("⚠️ بيانات قاعدة الشكاوى (Neon) مش متظبطة.\n\n"
                 "من Streamlit Cloud: ⋮ ← Settings ← Secrets، والصق:\n\n"
                 "[neon]\nhost = \"ep-....eu-central-1.aws.neon.tech\"\nport = 5432\ndbname = \"lamasat_complaints\"\n"
                 "user = \"neondb_owner\"\npassword = \"...\"\n\nوبعدين Save.")
        st.stop()


@st.cache_resource
def _conn():
    s = _neon_secrets()
    try:
        c = psycopg2.connect(host=str(s["host"]).strip(), port=int(s.get("port", 5432)), dbname=str(s["dbname"]).strip(),
                             user=str(s["user"]).strip(), password=str(s["password"]), sslmode="require", connect_timeout=15)
    except psycopg2.OperationalError as e:
        m = str(e)
        why = ("❌ الباسورد أو اليوزر غلط" if "password authentication" in m else
               "❌ الـ host غلط (لسه فيه .... أو ناقص حرف؟)" if ("translate host" in m or "Name or service" in m) else
               "❌ القاعدة مش موجودة — اتأكد إن dbname = lamasat_complaints" if "does not exist" in m else
               "❌ مفيش رد من Neon (جرّب تاني بعد دقيقة)" if "timeout" in m.lower() else "❌ مقدرتش أوصل لـ Neon")
        st.error(why + "\n\nالتفاصيل: " + m.split("\n")[0][:200])
        st.stop()
    c.autocommit = True
    with c.cursor() as cur:
        for q in COMP_TABLES:
            cur.execute(q)
    return c


def conn():
    c = _conn()
    try:
        with c.cursor() as cur:
            cur.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - Neon نام أو الاتصال اتقطع
        _conn.clear()
        c = _conn()
    return c


def q(sql, args=()):
    with conn().cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, args)
        return [dict(r) for r in cur.fetchall()]


def one(sql, args=()):
    r = q(sql, args)
    return r[0] if r else None


def x(sql, args=()):
    with conn().cursor() as cur:
        cur.execute(sql, args)
        return cur.rowcount


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def bump():
    """لمسات ديسك يحس بالتغيير ويحدّث الشاشة"""
    x("INSERT INTO comp_meta(k, v) VALUES('rev', %s) ON CONFLICT(k) DO UPDATE SET v=EXCLUDED.v", (str(time.time()),))


def clean_id(val):
    s = re.sub(r"[\u200b\u200c\u200d\u00a0\ufeff\u202a-\u202e]", "", str(val or "")).strip()
    return s[:-2] if re.fullmatch(r"\d+\.0", s) else s


def is_riyadh_type(t):
    return any(str(t or "").strip().startswith(p) for p in RIYADH_DELEGATE_PREFIXES)


def add_notification(order_id, comp_type, action_done, grp="general"):
    x("INSERT INTO comp_notifs(at, order_id, ctype, action, grp, usr) VALUES(%s,%s,%s,%s,%s,%s)",
      (now(), str(order_id), str(comp_type or ""), action_done, grp, BY))


def delivered(c):
    return c.get("out_kind") == "Delivered" or c.get("in_kind") == "Delivered"


# ====== الإشعارات في الشريط الجانبي ======
def notif_box(title, grp_list, key, bg_new, border_new):
    rows = q(f"SELECT * FROM comp_notifs WHERE grp IN ({','.join(['%s'] * len(grp_list))}) ORDER BY id DESC LIMIT 50", tuple(grp_list))
    unread = sum(1 for n in rows if not int(n["is_read"] or 0))
    st.markdown("---")
    st.markdown(f"### {title}" + (f" &nbsp;<span style='background:#e74c3c;color:white;border-radius:50%;padding:2px 8px;"
                                   f"font-size:14px;'>{unread}</span>" if unread else ""), unsafe_allow_html=True)
    a, b = st.columns(2)
    marks = ",".join(["%s"] * len(grp_list))
    if a.button("✅ تعليم الكل مقروء", key=f"all_read_{key}", use_container_width=True):
        x(f"UPDATE comp_notifs SET is_read=1 WHERE grp IN ({marks})", tuple(grp_list))
        st.rerun()
    if b.button("🗑️ مسح الكل", key=f"all_del_{key}", use_container_width=True):
        x(f"DELETE FROM comp_notifs WHERE grp IN ({marks})", tuple(grp_list))
        st.rerun()
    if not rows:
        st.info("لا توجد إشعارات")
        return
    for n in rows:
        new = not int(n["is_read"] or 0)
        st.markdown(f"""
        <div style='background:{bg_new if new else "#f8f9fa"};border:{border_new if new else "1px solid #dee2e6"};border-radius:8px;
                    padding:8px 10px;margin-bottom:4px;'>
            <div style='font-size:14px;font-weight:{"bold" if new else "normal"};color:#222;'>
                {NOTIF_ICON.get(n["action"], "🔔")} {n["action"]}{" 🆕" if new else ""}</div>
            <div style='font-size:13px;color:#333;margin-top:2px;'>📋 رقم الطلب: <b>{n["order_id"]}</b></div>
            <div style='font-size:12px;color:#555;'>📌 {n["ctype"]}</div>
            <div style='font-size:11px;color:#888;margin-top:3px;'>🕐 {n["at"]} · {n["usr"] or ""}</div>
        </div>""", unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        if new and c1.button("✅ مقروء", key=f"r_{n['id']}", use_container_width=True):
            x("UPDATE comp_notifs SET is_read=1 WHERE id=%s", (n["id"],))
            st.rerun()
        if c2.button("🗑️ حذف", key=f"d_{n['id']}", use_container_width=True):
            x("DELETE FROM comp_notifs WHERE id=%s", (n["id"],))
            st.rerun()


with st.sidebar:
    notif_box("🔔 الإشعارات", ["general", "policy"], "g", "#fff3cd", "2px solid #ffc107")
    notif_box("🏭 إشعارات المخزن", ["warehouse"], "w", "#d4edda", "2px solid #28a745")
    notif_box("🚴 إشعارات مندوب الرياض", ["riyadh"], "r", "#cce5ff", "2px solid #004085")

# ====== تحميل البيانات (كام استعلام بس) ======
types_list = [r["name"] for r in q("SELECT name FROM comp_types ORDER BY pos, name")]
open_rows = q("SELECT * FROM complaints WHERE state IN ('active','responded') ORDER BY created_at")
_ids = [c["id"] for c in open_rows]
rw_map, order_map = {}, {}
if _ids:
    for r in q("SELECT * FROM gs_rw WHERE order_id = ANY(%s)", (_ids,)):
        rw_map[r["order_id"]] = r
    for r in q("SELECT order_id, delegate FROM gs_orders WHERE order_id = ANY(%s)", (_ids,)):
        order_map[r["order_id"]] = r


def get_rw(cid):
    if cid in rw_map:
        return rw_map[cid]
    return one("SELECT * FROM gs_rw WHERE order_id=%s", (cid,))


def get_order_status(cid):
    o = order_map.get(cid) or one("SELECT delegate FROM gs_orders WHERE order_id=%s", (cid,))
    d = str((o or {}).get("delegate") or "").strip()
    if not o:
        return "⏳ تحت المتابعة"
    if d.lower() == "aramex":
        return "📦 مشحونة مع أرامكس الطلب الاساسي"
    return f"الطلب الاساسي 🚚 مشحونة مع مندوب الرياض ({d})" if d else "الطلب الاساسي ⏳ تحت المتابعة"


# ====== عرض الشكوى ======
_counter = {"n": 0}


def render_complaint(c, use_expander=True):
    _counter["n"] += 1
    label = f"🆔 {c['id']} | 📌 {c['ctype']} | 📅 {c['created_at']} {c['restored']} | {get_order_status(c['id'])}"
    block = st.expander(label) if use_expander else st.container(border=True)
    if not use_expander:
        st.markdown(f"**{label}**")
    with block:
        with st.form(key=f"form_{c['id']}_{c['state']}_{_counter['n']}"):
            st.write(f"📌 النوع الحالي: {c['ctype']}")
            st.write(f"📝 الملاحظات: {c['notes']}")
            st.write(f"✅ الإجراء: {c['action']}")
            st.caption(f"📅 تاريخ التسجيل: {c['created_at']} · آخر تعديل: {c['updated_at']} ({c['updated_by']})")
            rw = get_rw(c["id"])
            if rw:
                st.info(f"📦 سجل من ReturnWarehouse:\nرقم الطلب: {rw['order_id']}\nالفاتورة: {rw['invoice']}\nالتاريخ: {rw['day']}\n"
                        f"الزبون: {rw['customer']}\nالمبلغ: {rw['amount']}\nرقم الشحنة: {rw['awb']}\nالبيان: {rw['statement']}")
            new_type = st.selectbox("✏️ عدل نوع الشكوى", [c["ctype"]] + [t for t in types_list if t != c["ctype"]], index=0)
            new_notes = st.text_area("✏️ عدل الملاحظات", value=c["notes"])
            new_action = st.text_area("✏️ عدل الإجراء", value=c["action"])
            new_out = st.text_input("✏️ Outbound AWB", value=c["out_awb"])
            if c["out_awb"]:
                st.caption(f"🚚 الحالة: {c['out_status'] or '⏳ لسه ما اتحدثتش'}")
            new_in = st.text_input("✏️ Inbound AWB", value=c["in_awb"])
            if c["in_awb"]:
                st.caption(f"📦 الحالة: {c['in_status'] or '⏳ لسه ما اتحدثتش'}")
            col1, col2, col3, col4 = st.columns(4)
            s_save = col1.form_submit_button("💾 حفظ")
            s_del = col2.form_submit_button("🗑️ حذف")
            s_arch = col3.form_submit_button("📦 أرشفة")
            s_move = col4.form_submit_button("➡️ نقل للإجراءات المردودة" if c["state"] == "active" else "⬅️ رجوع للنشطة")

            def save():
                reset = ", out_status='', out_kind=''" if clean_id(new_out) != c["out_awb"] else ""
                reset += ", in_status='', in_kind=''" if clean_id(new_in) != c["in_awb"] else ""
                x(f"UPDATE complaints SET ctype=%s, notes=%s, action=%s, out_awb=%s, in_awb=%s, updated_at=%s, updated_by=%s{reset} WHERE id=%s",
                  (new_type, new_notes, new_action, clean_id(new_out), clean_id(new_in), now(), BY, c["id"]))
            if s_save:
                save()
                add_notification(c["id"], new_type, "حفظ شكوى")
                bump()
                st.success("✅ تم التعديل")
            if s_del:
                x("DELETE FROM complaints WHERE id=%s", (c["id"],))
                add_notification(c["id"], c["ctype"], "حذف شكوى")
                bump()
                st.warning("🗑️ تم حذف الشكوى")
            if s_arch:
                save()
                x("UPDATE complaints SET state='archive', updated_at=%s WHERE id=%s", (now(), c["id"]))
                add_notification(c["id"], new_type, "أرشفة شكوى")
                bump()
                st.success("♻️ الشكوى انتقلت للأرشيف")
            if s_move:
                save()
                to = "responded" if c["state"] == "active" else "active"
                x("UPDATE complaints SET state=%s, updated_at=%s WHERE id=%s", (to, now(), c["id"]))
                add_notification(c["id"], new_type, "نقل للمردودة" if to == "responded" else "رجوع للنشطة")
                bump()
                st.success("✅ انتقلت للإجراءات المردودة" if to == "responded" else "✅ انتقلت للنشطة")


# ====== العنوان ======
st.title("⚠️ نظام إدارة الشكاوى")
iban = [c["id"] for c in open_rows if c["ctype"].strip() == IBAN_TYPE]
if iban:
    st.warning(f"🏦 طلبات رقم الحساب والآيبان ({len(iban)}): {'، '.join(iban)}")

# ====== البحث ======
st.header("🔍 البحث عن شكوى")
search_id = st.text_input("أدخل رقم الشكوى للبحث")
if search_id.strip():
    c = one("SELECT * FROM complaints WHERE id=%s", (clean_id(search_id),))
    if c:
        st.success(f"✅ الشكوى موجودة في {'المردودة' if c['state'] == 'responded' else 'الأرشيف' if c['state'] == 'archive' else 'النشطة'}")
        render_complaint(c)
    else:
        st.error("⚠️ لم يتم العثور على الشكوى")

# ====== تسجيل شكوى جديدة ======
st.header("➕ تسجيل شكوى جديدة")
with st.form("add_complaint", clear_on_submit=True):
    comp_id = st.text_input("🆔 رقم الشكوى")
    comp_type = st.selectbox("📌 نوع الشكوى", ["اختر نوع الشكوى..."] + types_list, index=0)
    notes = st.text_area("📝 ملاحظات الشكوى")
    action = st.text_area("✅ الإجراء المتخذ")
    outbound_awb = st.text_input("✏️ Outbound AWB")
    inbound_awb = st.text_input("✏️ Inbound AWB")
    if st.form_submit_button("➕ إضافة"):
        cid = clean_id(comp_id)
        if not cid or comp_type == "اختر نوع الشكوى...":
            st.error("⚠️ لازم تدخل رقم الشكوى وتختار نوع صحيح")
        else:
            old = one("SELECT * FROM complaints WHERE id=%s", (cid,))
            t = now()
            if old and old["state"] in ("active", "responded"):
                st.error("⚠️ الشكوى موجودة بالفعل في النشطة أو المردودة")
            elif old:
                x("UPDATE complaints SET state='active', restored='🔄 مسترجعة', created_at=%s, updated_at=%s, updated_by=%s WHERE id=%s",
                  (t, t, BY, cid))
                add_notification(cid, old["ctype"], "رجوع للنشطة")
                bump()
                st.success("✅ الشكوى كانت في الأرشيف وتمت إعادتها للنشطة")
            else:
                stt = "responded" if action.strip() else "active"
                x("INSERT INTO complaints(id, ctype, notes, action, state, created_at, updated_at, out_awb, in_awb, created_by, updated_by) "
                  "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  (cid, comp_type, notes, action if stt == "responded" else "", stt, t, t, clean_id(outbound_awb), clean_id(inbound_awb), BY, BY))
                add_notification(cid, comp_type, "إضافة شكوى جديدة")
                bump()
                st.success("✅ تم تسجيل الشكوى في المردودة" if stt == "responded" else "✅ تم تسجيل الشكوى في النشطة")

# ====== الشكاوى النشطة ======
st.header("📋 الشكاوى النشطة:")
active = [c for c in open_rows if c["state"] == "active"]
if active:
    for c in active:
        render_complaint(c)
else:
    st.info("لا توجد شكاوى نشطة حالياً.")

# ====== المردودة حسب النوع ======
st.header("✅ الإجراءات المردودة حسب النوع:")
responded = [c for c in open_rows if c["state"] == "responded"]
if responded:
    for t in sorted({c["ctype"] for c in responded}):
        with st.expander(f"📌 نوع الشكوى: {t}"):
            rows = [c for c in responded if c["ctype"] == t]
            f1 = [c for c in rows if delivered(c) and not get_rw(c["id"])]
            f2 = [c for c in rows if delivered(c) and get_rw(c["id"])]
            others = [c for c in rows if not delivered(c)]
            for title, lst in (("📋 جاهز للمتابعة 1", f1), ("📋 جاهز للمتابعة 2", f2), ("📋 غير جاهز للمتابعة", others)):
                if lst:
                    st.markdown("---")
                    st.markdown(f"#### {title}")
                    for c in lst:
                        render_complaint(c, use_expander=False)
else:
    st.info("لا توجد شكاوى مردودة حالياً.")

# ====== تابات المتابعة السريعة ======
st.markdown("---")
st.header("⚡ تابات المتابعة السريعة")
f2_all = [c for c in responded if delivered(c) and c["id"] in rw_map]
riyadh_all = [c for c in responded if is_riyadh_type(c["ctype"]) and c["id"] in rw_map and not delivered(c)]
tab_f2, tab_r = st.tabs(["🏭 جاهز للمتابعة 2", "🚴 مندوب الرياض - جاهز للمتابعة"])
with tab_f2:
    if f2_all:
        for c in f2_all:
            render_complaint(c)
    else:
        st.info("لا توجد شكاوى جاهزة للمتابعة 2 حالياً.")
with tab_r:
    if riyadh_all:
        for c in riyadh_all:
            render_complaint(c)
    else:
        st.info("لا توجد شكاوى مندوب الرياض جاهزة للمتابعة حالياً.")

# ====== معلق أرامكس ======
st.markdown("---")
st.header("🚚 معلق ارامكس")
with st.form("add_aramex", clear_on_submit=True):
    order_id = st.text_input("🔢 رقم الطلب")
    status = st.text_input("📌 الحالة")
    act = st.text_area("✅ الإجراء المتخذ")
    if st.form_submit_button("➕ إضافة"):
        if order_id.strip() and status.strip() and act.strip():
            x("INSERT INTO comp_pending(order_id, status, action, created_at, state, updated_at, usr) VALUES(%s,%s,%s,%s,'pending',%s,%s)",
              (clean_id(order_id), status, act, now(), now(), BY))
            add_notification(order_id, "معلق أرامكس", "إضافة معلق أرامكس")
            bump()
            st.success("✅ تم تسجيل الطلب")
        else:
            st.error("⚠️ لازم تدخل رقم الطلب + الحالة + الإجراء")

st.subheader("📋 قائمة الطلبات المعلقة")
pend = q("SELECT * FROM comp_pending WHERE state='pending' ORDER BY created_at")
if pend:
    for p in pend:
        with st.expander(f"📦 طلب {p['order_id']}"):
            st.write(f"📌 الحالة الحالية: {p['status']}")
            st.write(f"✅ الإجراء الحالي: {p['action']}")
            st.caption(f"📅 تاريخ الإضافة: {p['created_at']}")
            with st.form(key=f"form_aramex_{p['id']}"):
                ns = st.text_input("✏️ عدل الحالة", value=p["status"])
                na = st.text_area("✏️ عدل الإجراء", value=p["action"])
                c1, c2, c3 = st.columns(3)
                if c1.form_submit_button("💾 حفظ"):
                    x("UPDATE comp_pending SET status=%s, action=%s, updated_at=%s, usr=%s WHERE id=%s", (ns, na, now(), BY, p["id"]))
                    add_notification(p["order_id"], "معلق أرامكس", "تعديل معلق أرامكس")
                    bump()
                    st.success("✅ تم تعديل الطلب")
                if c2.form_submit_button("🗑️ حذف"):
                    x("DELETE FROM comp_pending WHERE id=%s", (p["id"],))
                    add_notification(p["order_id"], "معلق أرامكس", "حذف شكوى")
                    bump()
                    st.warning("🗑️ تم حذف الطلب")
                if c3.form_submit_button("📦 أرشفة"):
                    x("UPDATE comp_pending SET state='archive', status=%s, action=%s, updated_at=%s WHERE id=%s", (ns, na, now(), p["id"]))
                    add_notification(p["order_id"], "معلق أرامكس", "أرشفة معلق أرامكس")
                    bump()
                    st.success("♻️ تم أرشفة الطلب")
else:
    st.info("لا توجد شكاوى أرامكس معلقة.")

# ====== أرشيف أرامكس ======
st.markdown("---")
st.header("📦 أرشيف أرامكس:")
arch = q("SELECT * FROM comp_pending WHERE state='archive' ORDER BY updated_at DESC LIMIT 300")
if arch:
    for p in arch:
        with st.expander(f"📦 أرشيف طلب {p['order_id']}"):
            st.write(f"📌 الحالة عند الأرشفة: {p['status']}")
            st.write(f"✅ الإجراء: {p['action']}")
            st.caption(f"📅 تاريخ الإضافة: {p['created_at']}")
            c1, c2 = st.columns(2)
            if c1.button(f"⬅️ إرجاع {p['order_id']} إلى معلق ارامكس", key=f"ret_{p['id']}"):
                x("UPDATE comp_pending SET state='pending', updated_at=%s WHERE id=%s", (now(), p["id"]))
                add_notification(p["order_id"], "معلق أرامكس", "رجوع للنشطة")
                bump()
                st.success(f"✅ تم إعادة {p['order_id']} لمعلق ارامكس")
            if c2.button(f"🗑️ حذف {p['order_id']} من الأرشيف", key=f"del_{p['id']}"):
                x("DELETE FROM comp_pending WHERE id=%s", (p["id"],))
                add_notification(p["order_id"], "معلق أرامكس", "حذف شكوى")
                bump()
                st.warning(f"🗑️ تم حذف {p['order_id']} من أرشيف أرامكس")
else:
    st.info("لا توجد شكاوى أرامكس مؤرشفة.")

_tr = one("SELECT v FROM comp_meta WHERE k='last_track'")
st.caption("حالة بوالص أرامكس بيحدّثها LamasatDesk كل نص ساعة" + (f" · آخر تحديث: {_tr['v'][:60]}" if _tr else "")
           + " · الإشعارات في الشريط الجانبي.")
