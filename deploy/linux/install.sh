#!/bin/sh
# Bare-metal Linux install (Debian/Ubuntu, or any distro with python3 + venv).
#
#   ./deploy/linux/install.sh /opt/it-helpdesk
#
# It copies the project if needed, creates the virtual environment, installs the
# requirements, writes config.ini and creates an empty database with the first
# admin account. It then prints the sudo commands that put the app under
# systemd, so you can run them yourself and see them.
set -eu

APP_DIR="${1:-/opt/it-helpdesk}"
PROJECT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"

echo "Project folder: $PROJECT_DIR"
echo "Install folder: $APP_DIR"

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 is not installed. On Debian/Ubuntu: sudo apt install python3 python3-venv" >&2
    exit 1
fi

PY_VERSION="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
echo "Python $PY_VERSION"
case "$PY_VERSION" in
    3.1[0-9]|3.[2-9][0-9]) : ;;
    *) echo "ERROR: Python 3.10 or newer is required (found $PY_VERSION)." >&2; exit 1 ;;
esac

if [ "$PROJECT_DIR" != "$APP_DIR" ]; then
    echo "Copying the project to $APP_DIR ..."
    mkdir -p "$APP_DIR"
    cp -a "$PROJECT_DIR/." "$APP_DIR/"
fi

cd "$APP_DIR"

if [ ! -d .venv ]; then
    echo "Creating the virtual environment ..."
    if ! python3 -m venv .venv; then
        echo "ERROR: could not create the venv. On Debian/Ubuntu: sudo apt install python3-venv" >&2
        exit 1
    fi
fi

echo "Installing the requirements ..."
.venv/bin/python -m pip install --upgrade pip --quiet
.venv/bin/python -m pip install -r requirements.txt

if [ ! -f config.ini ]; then
    cp config.ini.example config.ini
    echo "Created config.ini (host 0.0.0.0, port 8080)."
fi

# init_db.py is idempotent: it creates the database when missing, and when one is
# already there it reports what it holds (including a warning about demo data).
.venv/bin/python init_db.py

echo
echo "Next steps (as root):"
echo "  sudo useradd -r -s /usr/sbin/nologin helpdesk"
echo "  sudo chown -R helpdesk:helpdesk $APP_DIR"
echo "  sudo cp $APP_DIR/deploy/linux/it-helpdesk.service /etc/systemd/system/"
echo "  sudo systemctl daemon-reload"
echo "  sudo systemctl enable --now it-helpdesk"
echo "  sudo systemctl status it-helpdesk"
echo
echo "Firewall (if enabled):  sudo ufw allow 8080/tcp"
echo "Nightly backup:         sudo crontab -u helpdesk -e   (see deploy/linux/backup.cron)"
