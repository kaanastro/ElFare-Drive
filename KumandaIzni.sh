#!/bin/sh
# One-time setup for the game mode: lets the logged-in user create ElFare's
# virtual Xbox controller (/dev/uinput). Same rule as Steam's steam-devices.
set -eu
rule=/etc/udev/rules.d/60-elfare-uinput.rules
echo "ElFare oyun modu için sanal kumanda izni veriliyor (sudo parolası istenir)."
printf '%s\n' \
    '# ElFare oyun modu: oturumdaki kullanıcı sanal kumanda oluşturabilir.' \
    'KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"' \
    | sudo tee "$rule" >/dev/null
sudo modprobe uinput 2>/dev/null || true
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --name-match=/dev/uinput
sleep 1
if [ -w /dev/uinput ]; then
    echo "Tamam. ElFare'de Oyun modu artık sanal Xbox kumandası oluşturabilir."
else
    echo "Kural yazıldı ama izin henüz geçerli değil. Oturumu kapatıp açınca geçerli olur."
fi
echo "Geri almak için: sudo rm $rule"
