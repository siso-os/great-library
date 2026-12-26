# VHS v2 light hero demo for siso-os/great-library (100% offline, stdlib Python only)
Output hero-light.mp4

Set Shell "bash"
Set FontSize 20
Set Width 1200
Set Height 680
Set Framerate 30
Set Padding 24
Set TypingSpeed 35ms
Set Theme "Catppuccin Latte"

Hide
Type "export PS1='$ ' TZ=UTC PYTHONDONTWRITEBYTECODE=1"
Enter
Type "clear"
Enter
Sleep 300ms
Show

Sleep 400ms
Type "# 100% offline lookup — zero network calls, zero third-party deps"
Enter
Sleep 500ms
Type "python3 engines/library/library.py find how do agents avoid merge conflicts"
Enter
Sleep 3.5s

Type "python3 engines/library/library.py bench"
Enter
Sleep 6s

Type "python3 engines/library/emit_site_facts.py --check"
Enter
Sleep 3s
