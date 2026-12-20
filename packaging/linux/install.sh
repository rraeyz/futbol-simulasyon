#!/bin/sh
# Futbol Mac Simulasyonu - Linux kurulumu (yonetici izni gerekmez).
#   curl -fsSL https://github.com/rraeyz/futbol-simulasyon/releases/latest/download/install.sh | sh
# Kaldirmak icin:  sh install.sh --uninstall   (veriler ~/.local/share/futbolsim/data altinda kalir)
# Kurulu surum en yeniyse bir sey indirmez; yeniden kurmak icin:  ... | sh -s -- --force
# --start: kurulumdan sonra programi baslatir (uygulama icinden guncellemede kullanilir).
set -eu
cd "$HOME"  # program klasorunden calistirilirsa (uygulama icinden guncelleme) o klasor silinir; getcwd hatasi

REPO="rraeyz/futbol-simulasyon"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/futbolsim/app"
BIN_DIR="$HOME/.local/bin"
DESKTOP_FILE="${XDG_DATA_HOME:-$HOME/.local/share}/applications/futbolsim.desktop"
TARBALL_URL="${FUTBOLSIM_TARBALL:-https://github.com/$REPO/releases/latest/download/futbolsim-linux.tar.gz}"
DESKTOP_DIR=$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$APP_DIR" "$BIN_DIR/futbolsim" "$DESKTOP_FILE" "$DESKTOP_DIR/futbolsim.desktop" \
        "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/futbolsim.desktop"
    echo "Kaldırıldı. Verileriniz: ${XDG_DATA_HOME:-$HOME/.local/share}/futbolsim/data"
    exit 0
fi

FORCE=0
START=0
for arg in "$@"; do
    case "$arg" in
        --force) FORCE=1 ;;
        --start) START=1 ;;
    esac
done
version_of() { sed -n 's/^version = "\(.*\)"/\1/p' "$1/pyproject.toml" 2>/dev/null | head -1; }
start_app() {
    if [ "$START" = 1 ]; then
        echo "==> Program başlatılıyor"
        if [ ! -x "$APP_DIR/.venv/bin/futbolsim" ]; then
            echo "Başlatıcı bulunamadı. --force ile yeniden kurun." >&2
            exit 1
        fi
        nohup "$APP_DIR/.venv/bin/futbolsim" </dev/null >"$APP_DIR/../baslatma.log" 2>&1 &
    fi
}
CURRENT=$(version_of "$APP_DIR")
LATEST=""
case "$TARBALL_URL" in
    http*) LATEST=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null \
        | sed -n 's/.*"tag_name": *"v\{0,1\}\([^"]*\)".*/\1/p' | head -1) || true ;;
esac

echo "==> Futbol Maç Simülasyonu"
if [ -n "$CURRENT" ]; then echo "    Kurulu sürüm: v$CURRENT"; else echo "    Kurulu sürüm: yok"; fi
if [ -n "$LATEST" ]; then echo "    En yeni sürüm: v$LATEST"; fi
if [ -n "$CURRENT" ] && [ "$CURRENT" = "$LATEST" ] && [ "$FORCE" = 0 ]; then
    echo "==> Zaten en güncel sürüm kurulu (v$CURRENT); bir şey indirilmedi."
    echo "    Yine de yeniden kurmak için komutun sonuna:  sh -s -- --force"
    start_app
    exit 0
fi
if [ -n "$CURRENT" ]; then
    echo "==> v$CURRENT${LATEST:+ -> v$LATEST} güncelleniyor (verileriniz ve anahtarlarınız korunur)"
else
    echo "==> Kuruluyor${LATEST:+: v$LATEST}"
fi
if pgrep -f "$APP_DIR/" >/dev/null 2>&1; then
    echo "==> Çalışan program kapatılıyor (kurulumdan sonra yeniden açılacak)"
    pkill -f "$APP_DIR/" || true
    sleep 2
    START=1
fi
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
Actions=quit;

[Desktop Action quit]
Name=Programı kapat
Exec=pkill -f $APP_DIR/
DESKTOP
chmod +x "$DESKTOP_FILE"
if [ -d "$DESKTOP_DIR" ]; then
    cp "$DESKTOP_FILE" "$DESKTOP_DIR/futbolsim.desktop"
    chmod +x "$DESKTOP_DIR/futbolsim.desktop"
    gio set "$DESKTOP_DIR/futbolsim.desktop" metadata::trusted true 2>/dev/null || true
fi
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$(dirname "$DESKTOP_FILE")" || true

echo ""
echo "Kurulum tamam: v$(version_of "$APP_DIR"). Uygulama menüsünden ya da masaüstünden 'Futbol Maç Simülasyonu'nu"
echo "açın (terminalden: futbolsim). Program açılınca tarayıcıda kendiliğinden bir sekme açılır."
echo "Kapatmak için programın sol menüsündeki 'Programı kapat' düğmesi."
start_app
