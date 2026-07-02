# LinkFlow — URL Shortener & Analytics

A sleek URL shortener with click analytics, geographic tracking, device detection, and a dashboard to see what's performing.

## Features

- **Shorten URLs** — Generate short, memorable links
- **Click Analytics** — Track clicks, devices, locations, referrers
- **Dashboard** — Visual charts for link performance
- **QR Codes** — Auto-generate QR codes per link
- **Expiration** — Set expiry dates on links
- **Password Protection** — Optional link password protection
- **API** — Full REST API for integrations

## Quick Start

```bash
cd urlshort
pip install -r requirements.txt
python app.py init
python app.py shorten "https://your-long-url.com" --code "mycode"
python app.py analytics mycode
python app.py dashboard
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/shorten` | Create short URL |
| GET | `/<code>` | Redirect short URL |
| GET | `/api/links` | List all links |
| GET | `/api/analytics/<code>` | Get link stats |
| GET | `/qr/<code>` | Generate QR code |
| DELETE | `/api/links/<code>` | Delete link |

## Tech Stack

`Flask` `SQLite` `ShortUUID` `QRCode` `Chart.js`

---

*Built with Python Flask — every click tells a story.*
"# jobtracker" 
"# urlshort" 
