"""
LinkFlow — URL Shortener & Analytics
"""
import os
import shortuuid
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, redirect, send_file, abort, render_template_string
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
import qrcode
import io
import base64

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///linkflow.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
CORS(app)
db = SQLAlchemy(app)


# ── Models ──────────────────────────────────────────────────────────
class Link(db.Model):
    __tablename__ = 'links'
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(10), unique=True, nullable=False, index=True)
    original_url = db.Column(db.String(2048), nullable=False)
    title = db.Column(db.String(255), default='')
    password = db.Column(db.String(255), nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    click_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)

    def is_expired(self):
        return self.expires_at and datetime.utcnow() > self.expires_at

    def to_dict(self):
        return {
            'code': self.code,
            'original_url': self.original_url,
            'short_url': f'{request.host_url}{self.code}',
            'title': self.title,
            'click_count': self.click_count,
            'created_at': self.created_at.isoformat(),
            'expires_at': self.expires_at.isoformat() if self.expired_at else None,
            'is_expired': self.is_expired(),
        }


class Click(db.Model):
    __tablename__ = 'clicks'
    id = db.Column(db.Integer, primary_key=True)
    link_id = db.Column(db.Integer, db.ForeignKey('links.id'), nullable=False)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(500), nullable=True)
    referrer = db.Column(db.String(500), nullable=True)
    country = db.Column(db.String(100), nullable=True)
    city = db.Column(db.String(200), nullable=True)
    device = db.Column(db.String(50), default='Unknown')
    browser = db.Column(db.String(100), default='Unknown')
    os_type = db.Column(db.String(50), default='Unknown')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    link = db.relationship('Link', backref=db.backref('clicks', lazy=True)

    def detect_device(self, ua):
        if not ua:
            return 'Unknown', 'Unknown', 'Unknown'
        ua = ua.lower()
        if 'mobile' in ua or 'android' in ua or 'iphone' in ua:
            device = 'Mobile'
        elif 'tablet' in ua or 'ipad' in ua:
            device = 'Tablet'
        else:
            device = 'Desktop'
        browsers = ['chrome', 'firefox', 'safari', 'edge', 'opera']
        browser = next((b.capitalize() for b in browsers if b in ua), 'Other')
        systems = [('windows', 'Windows'), ('mac os', 'macOS'), ('linux', 'Linux'), ('android', 'Android'), ('iphone', 'iOS')]
        os_type = next((s[1] for p, s in systems if p in ua), 'Other')
        return device, browser, os_type


# ── Routes ────────────────────────────────────────────────────────────
@app.route('/<code>')
def redirect_short(code):
    link = Link.query.filter_by(code=code, is_active=True).first()
    if not link:
        abort(404)
    if link.is_expired():
        abort(410)
    if link.password:
        pw = request.args.get('pw')
        if pw != link.password:
            return jsonify({'error': 'Password required', 'code': code}), 403

    # Track click
    ua = request.headers.get('User-Agent', '')
    device, browser, os_type = detect_device_from_ua(ua)
    click = Click(
        link_id=link.id,
        ip_address=request.remote_addr,
        user_agent=ua,
        referrer=request.referrer,
        device=device, browser=browser, os_type=os_type,
        country='ID',  # Simplified — use MaxMind GeoIP for production
        city='Bogor',
    )
    db.session.add(click)
    link.click_count += 1
    db.session.commit()
    return redirect(link.original_url, code=302)


@app.route('/api/shorten', methods=['POST'])
def shorten():
    data = request.get_json or {}
    url = data.get('url') or request.form.get('url')
    if not url:
        return jsonify({'error': 'URL is required'}), 400
    if not url.startswith(('http://', 'https://'):
        url = 'https://' + url

    code = data.get('code') or shortuuid.uuid()[:6]
    if Link.query.filter_by(code=code).first():
        return jsonify({'error': 'Code already taken'}), 409

    title = data.get('title', '')
    password = data.get('password')
    expires_days = data.get('expires_days')

    expires_at = None
    if expires_days:
        expires_at = datetime.utcnow() + timedelta(days=int(expires_days))

    link = Link(
        code=code, original_url=url, title=title,
        password=password, expires_at=expires_at
    )
    db.session.add(link)
    db.session.commit()

    return jsonify({
        **link.to_dict(),
        'short_url': f'{request.url_root}{code}',
        'qr_code': f'{request.url_root}qr/{code}',
    }), 201


@app.route('/api/links')
def list_links():
    links = Link.query.order_by(Link.created_at.desc()).all()
    return jsonify([{
        **l.to_dict(),
        'short_url': f'{request.host_url}{l.code}'
    } for l in links])


@app.route('/api/analytics/<code>')
def analytics(code):
    link = Link.query.filter_by(code=code).first_or_404()
    clicks = Click.query.filter_by(link_id=link.id).order_by(Click.created_at.desc()).all()
    return jsonify({
        **link.to_dict(),
        'clicks': [format_click(c) for c in clicks],
        'device_breakdown': get_device_breakdown(clicks),
        'referrer_breakdown': get_referrer_breakdown(clicks),
        'daily_clicks': get_daily_clicks(clicks),
    })


@app.route('/qr/<code>.png')
def qr_code(code):
    link = Link.query.filter_by(code=code).first_or_404()
    url = f'{request.host_url}{code}'
    qr = qrcode.QRCode(version=1, box_size=10, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#3B2A1A", back_color="#F5ECD7")
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    buf.seek(0)
    return send_file(buf, mimetype='image/png')


@app.route('/api/links/<code>', methods=['DELETE'])
def delete_link(code):
    link = Link.query.filter_by(code=code).first_or_404()
    db.session.delete(link)
    db.session.commit()
    return jsonify({'deleted': True})


# ── Helpers ──────────────────────────────────────────────────────────
def detect_device_from_ua(ua):
    if not ua:
        return 'Unknown', 'Unknown', 'Unknown'
    ua = ua.lower()
    if 'mobile' in ua or 'android' in ua or 'iphone' in ua:
        device = 'Mobile'
    elif 'tablet' in ua or 'ipad' in ua:
        device = 'Tablet'
    else:
        device = 'Desktop'
    browsers = [('chrome', 'Chrome'), ('firefox', 'Firefox'), ('safari', 'Safari'), ('edge', 'Edge'), ('opera', 'Opera')]
    browser = next((b[1] for k, b in browsers if k in ua), 'Other')
    systems = [('windows', 'Windows'), ('mac os', 'macOS'), ('linux', 'Linux'), ('android', 'Android'), ('iphone os', 'iOS')]
    os_type = next((s[1] for k, s in systems if k in ua), 'Other')
    return device, browser, os_type


def format_click(c):
    return {
        'ip': c.ip_address,
        'device': c.device,
        'browser': c.browser,
        'os': c.os_type,
        'referrer': c.referrer or 'Direct',
        'country': c.country,
        'city': c.city,
        'timestamp': c.created_at.isoformat() if c.created_at else None,
    }


def get_device_breakdown(clicks):
    from collections import Counter
    devices = Counter(c.device for c in clicks)
    total = len(clicks) or 1
    return [{'device': k, 'count': v, 'pct': round(v/total*100, 1)} for k, v in devices.most_common()]


def get_referrer_breakdown(clicks):
    from collections import Counter
    refs = Counter(c.referrer or 'Direct' for c in clicks)
    return [{'referrer': k, 'count': v} for k, v in refs.most_common(10)]


def get_daily_clicks(clicks):
    from collections import Counter
    days = Counter(c.created_at.strftime('%Y-%m-%d') for c in clicks if c.created_at)
    return [{'date': k, 'clicks': v} for k, v in sorted(days.items())]


# ── Dashboard HTML ────────────────────────────────────────────────────
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>LinkFlow Dashboard</title>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Plus Jakarta Sans',sans-serif;background:#FBF6EE;color:#3B2A1A;padding:2rem}
h1{font-size:1.5rem;font-weight:800;margin-bottom:2rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:1.5rem}
.card{background:#fff;border:1px solid rgba(59,42,26,0.1);border-radius:16px;padding:1.5rem}
.card h3{font-size:0.75rem;text-transform:uppercase;letter-spacing:0.1em;color:#8B7355;margin-bottom:0.75rem}
.big{font-size:2.5rem;font-weight:900;letter-spacing:-0.03em}
table{width:100%;border-collapse:collapse;font-size:0.875rem}
th{text-align:left;padding:0.5rem;border-bottom:1px solid rgba(59,42,26,0.1);color:#8B7355;text-transform:uppercase;font-size:0.7rem;letter-spacing:0.08em}
td{padding:0.75rem 0.5rem;border-bottom:1px solid rgba(59,42,26,0.05)}
a{color:#C1440E;text-decoration:none}
a:hover{text-decoration:underline}
.badge{display:inline-block;padding:2px 10px;border-radius:100px;font-size:0.7rem;font-weight:700}
.bg1{background:rgba(193,68,14,0.1);color:#C1440E}
input{padding:0.75rem 1rem;border:1px solid rgba(59,42,26,0.2);border-radius:8px;font-family:inherit;width:100%}
button{padding:0.75rem 1.5rem;background:#C1440E;color:#fff;border:none;border-radius:8px;font-weight:700;cursor:pointer;font-family:inherit}
button:hover{background:#A33A0C}
</style>
</head>
<body>
<h1>LinkFlow Dashboard</h1>
<div class="grid">
<div class="card"><h3>Total Links</h3><div class="big" id="total-links">-</div></div>
<div class="card"><h3>Total Clicks</h3><div class="big" id="total-clicks">-</div></div>
<div class="card"><h3>Top Link</h3><div id="top-link" style="font-size:1rem;padding-top:0.5rem">-</div></div>
</div>
<div class="card" style="margin-top:1.5rem">
<h3>All Links</h3>
<table id="links-table">
<thead><tr><th>Short URL</th><th>Original</th><th>Clicks</th><th>Created</th></tr></thead>
<tbody id="links-tbody"></tbody>
</table>
</div>
<script>
fetch('/api/links').then(r=>r.json()).then(links=>{
document.getElementById('total-links').textContent=links.length;
document.getElementById('total-clicks').textContent=links.reduce((a,l)=>a+l.click_count,0);
if(links.length){const top=links.sort((a,b)=>b.click_count-a.click_count)[0];
document.getElementById('top-link').innerHTML=`<a href="/${top.code}">${top.code}</a> — ${top.click_count} clicks`;}
const tbody=document.getElementById('links-tbody');
links.forEach(l=>{
const tr=document.createElement('tr');
tr.innerHTML=`<td><a href="/${l.code}">${l.short_url}</a></td><td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${l.original_url}</td><td>${l.click_count}</td><td>${new Date(l.created_at).toLocaleDateString()}</td>`;
tbody.appendChild(tr);
});
});
</script>
</body></html>
"""

@app.route('/dashboard')
def dashboard():
    return render_template_string(DASHBOARD_HTML)


# ── Init ──────────────────────────────────────────────────────────────
@app.cli.command('init')
def init():
    """Initialize database."""
    db.create_all()
    print('✓ LinkFlow database initialized.')


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True, port=5001)
