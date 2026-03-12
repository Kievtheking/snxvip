VIP SEÑAL X - Guía rápida

1) Coloca estos archivos en tu proyecto/replit:
- main.py
- .env
- requirements.txt
- sticker.webp
- vip_scoreboard_banner.jpg (opcional, pero recomendado)

2) Rellena el .env con:
- TELEGRAM_TOKEN y TELEGRAM_CHAT_ID (si vas a usar 1 solo bot/canal)
  o
- TELEGRAM_BOT_TOKENS y TELEGRAM_CHAT_IDS (si vas a usar varios)
- TWELVE_DATA_API_KEY

3) Instala dependencias:
   pip install -r requirements.txt

4) Ejecuta:
   python3 main.py

Qué hace esta versión VIP:
- Envía señales VIP con gráfico y explicación técnica.
- Usa horarios fijos:
  00:00, 00:40, 01:20, 02:00,
  09:00, 09:35, 10:10, 10:45, 11:20,
  14:30, 14:55, 15:20, 15:45, 16:10, 16:35, 17:00,
  20:00, 20:20, 20:40, 21:00, 21:15, 21:35, 21:55
- Valida WIN DIRECTO / WIN GALE 1 / WIN GALE 2 / LOSS.
- Envía sticker de WIN en reply.
- Envía placar diario a las 22:00 con banner + texto.

Notas importantes:
- El placar de las 22:00 refleja los resultados cerrados hasta ese momento.
- Si un señal de las 21:55 sigue abierto o en gale a las 22:00, aparecerá como pendiente.
- Si el gráfico falla, el señal igual se envía normalmente.
