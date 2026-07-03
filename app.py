import os, io, qrcode
import shortuuid
from datetime import datetime
from flask import Flask, request, jsonify, redirect, send_file, abort
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///linkflow.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
CORS(app)
db = SQLAlchemy(app)


class Link(db.Model):
    __tablename__ = "links"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(10), unique=True, nullable=False, index=True)
    original_url = db.Column(db.String(2048), nullable=False)
    title = db.Column(db.String(255), default="")
    password = db.Column(db.String(255), nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    click_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)

    def is_expired(self):
        if not self.expires_at:
            return False
        return datetime.utcnow() > self.expires_at

    def to_dict(self):
        return {
            "code": self.code,
            "original_url": self.original_url,
            "short_url": f"/{self.code}",
            "title": self.title,
            "click_count": self.click_count,
            "created_at": self.created_at.isoformat() if self.created_at else "",
            "is_expired": self.is_expired(),
        }


class Click(db.Model):
    __tablename__ = "clicks"
    id = db.Column(db.Integer, primary_key=True)
    link_id = db.Column(db.Integer, db.ForeignKey("links.id"), nullable=False)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(500))
    referrer = db.Column(db.String(500))
    device = db.Column(db.String(50), default="Desktop")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    link = db.relationship("Link", backref="clicks")
    country = db.Column(db.String(100), default="ID")
    city = db.Column(db.String(200), default="Unknown")


@app.route("/<code>")
def redirect_short(code):
    link = Link.query.filter_by(code=code, is_active=True).first()
    if not link:
        abort(404)
    if link.is_expired():
        abort(410)
    ua = request.headers.get("User-Agent", "").lower()
    device = "Mobile" if any(d in ua for d in ["mobile", "android", "iphone"] else "Desktop"
    click = Click(link_id=link.id, ip_address=request.remote_addr,
                  user_agent=request.headers.get("User-Agent", ""),
                  referrer=request.referrer, device=device)
    db.session.add(click)
    link.click_count = (link.click_count or 0) + 1
    db.session.commit()
    return redirect(link.original_url, code=302)


@app.route("/api/shorten", methods=["POST"])
def shorten():
    data = request.get_json() or {}
    url = data.get("url", "")
    if not url:
        return jsonify({"error": "url is required"}), 400
    if not url.startswith(("http://", "https://"):
        url = "https://" + url
    code = data.get("code") or shortuuid.uuid()[:6]
    if Link.query.filter_by(code=code).first():
        return jsonify({"error": "code already taken"}), 409
    link = Link(
        code=code,
        original_url=url,
        title=data.get("title", ""),
        password=data.get("password"),
    )
    db.session.add(link)
    db.session.commit()
    return jsonify({
        **link.to_dict(),
        "short_url": f"/{code}",
    }), 201


@app.route("/api/links")
def list_links():
    links = Link.query.order_by(Link.created_at.desc()).all()
    return jsonify([l.to_dict() for l in links])


@app.route("/api/analytics/<code>")
def analytics(code):
    link = db.session.get(Link, code) or Link.query.filter_by(code=code).first()
    if not link:
        abort(404)
    clicks = Click.query.filter_by(link_id=link.id).order_by(Click.created_at.desc()).all()
    return jsonify({
        **link.to_dict(),
        "clicks": [format_click(c) for c in clicks],
    })


@app.route("/qr/<code>.png")
def qr_code(code):
    link = Link.query.filter_by(code=code).first() or db.session.get(Link, code)
    if not link:
        abort(404)
    url = f"{request.host_url}{code}"
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


def format_click(c):
    return {
        "ip": c.ip_address or "",
        "device": c.device,
        "referrer": c.referrer or "Direct",
        "timestamp": c.created_at.isoformat() if c.created_at else "",
    }


@app.route("/api/links/<code>", methods=["DELETE"])
def delete_link(code):
    link = Link.query.filter_by(code=code).first()
    if not link:
        abort(404)
    db.session.delete(link)
    db.session.commit()
    return jsonify({"deleted": True})


@app.cli.command("init")
def init():
    db.create_all()
    print("LinkFlow DB ready.")


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True, port=5001)
