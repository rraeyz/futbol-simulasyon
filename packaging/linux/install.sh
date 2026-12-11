#!/bin/sh
# Futbol Mac Simulasyonu - Linux kurulumu (yonetici izni gerekmez).
#   curl -fsSL https://github.com/rraeyz/futbol-simulasyon/releases/latest/download/install.sh | sh
# Kaldirmak icin:  sh install.sh --uninstall   (veriler ~/.local/share/futbolsim/data altinda kalir)
set -eu

REPO="rraeyz/futbol-simulasyon"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/futbolsim/app"
BIN_DIR="$HOME/.local/bin"
DESKTOP_FILE="${XDG_DATA_HOME:-$HOME/.local/share}/applications/futbolsim.desktop"
TARBALL_URL="${FUTBOLSIM_TARBALL:-https://github.com/$REPO/releases/latest/download/futbolsim-linux.tar.gz}"
DESKTOP_DIR=$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$APP_DIR" "$BIN_DIR/futbolsim" "$DESKTOP_FILE" "$DESKTOP_DIR/futbolsim.desktop"
    echo "Kaldırıldı. Verileriniz: ${XDG_DATA_HOME:-$HOME/.local/share}/futbolsim/data"
    exit 0
fi

echo "==> Futbol Maç Simülasyonu kuruluyor"
if ! command -v uv >/dev/null 2>&1 && [ ! -x "$BIN_DIR/uv" ]; then
    echo "==> uv (Python paket yöneticisi) kuruluyor"
    curl -fsSL https://astral.sh/uv/install.sh | sh
fi
UV=$(command -v uv 2>/dev/null || echo "$BIN_DIR/uv")

echo "==> Program indiriliyor"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$BIN_DIR" "$(dirname "$DESKTOP_FILE")"
case "$TARBALL_URL" in
    http*) curl -fsSL "$TARBALL_URL" | tar -xz -C "$APP_DIR" ;;
    *) tar -xzf "$TARBALL_URL" -C "$APP_DIR" ;;
esac

echo "==> Python ve paketler hazırlanıyor (ilk kurulumda birkaç dakika sürebilir)"
"$UV" sync --frozen --no-dev --project "$APP_DIR" --quiet

ln -sf "$APP_DIR/.venv/bin/futbolsim" "$BIN_DIR/futbolsim"
cat > "$DESKTOP_FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Futbol Maç Simülasyonu
Comment=Maç, sezon ve turnuva olasılıkları
Exec=$APP_DIR/.venv/bin/futbolsim
Icon=$APP_DIR/packaging/icon.png
Terminal=false
Categories=Utility;Sports;
DESKTOP
chmod +x "$DESKTOP_FILE"
if [ -d "$DESKTOP_DIR" ]; then
    cp "$DESKTOP_FILE" "$DESKTOP_DIR/futbolsim.desktop"
    chmod +x "$DESKTOP_DIR/futbolsim.desktop"
    gio set "$DESKTOP_DIR/futbolsim.desktop" metadata::trusted true 2>/dev/null || true
fi
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$(dirname "$DESKTOP_FILE")" || true

echo ""
echo "Kurulum tamam. Uygulama menüsünden ya da masaüstünden 'Futbol Maç Simülasyonu'nu açın"
echo "(terminalden: futbolsim). Program açılınca tarayıcıda kendiliğinden bir sekme açılır."
