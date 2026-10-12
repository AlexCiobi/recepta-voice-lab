# voice-lab

Aici pornește proiectul nou de voce (după răspunsul de la Claude for Startups).
Linia de acum, pe Vapi, rămâne cum e până alegem.

## Ce urmează
Probă de o zi, pe aceleași 4 întrebări (program, prețuri, loc liber mâine, la revedere), măsurate la fel:
- B: platforma de agenți ElevenLabs, cu vocea de acum (gbLy9ep70G3JW53cTzFC).
- C: sistemul nostru (Pipecat) la Frankfurt, număr românesc, transcriere Soniox în Europa, Haiku, vocea ElevenLabs.
Ținta: răspuns direct în ~2 s de la ultimul cuvânt al clientului, ca la concurent.

## Chei
`.env` (neurmărit, doar pe Mac): ELEVENLABS_API_KEY, SONIOX_API_KEY. Le pune Alexandru, nu se scriu în chat.

## Unelte (tools/)
- `speaker_call.py <nume>`: telefonul pe difuzor lângă Mac. Mac-ul ascultă salutul, pune întrebările cu vocea Ioana și măsoară din microfon pauza dintre ultimul sunet al întrebării și primul sunet al răspunsului. Nimeni nu vorbește în cameră cât rulează.
- `runs.py`: verifică în înregistrare bucățile de sunet din jurul fiecărei întrebări (prinde coada întrebării luată drept răspuns).
- `ws_call.py`: apel de test prin internet la Vapi, cu întrebările din `questions/` (scriptul le caută în `wscall/`, copiază-le acolo).
- `vapi_calls.py`, `probe.py`, `probe_chat.py`, `ttft.py`, `segments.py`: jurnale Vapi, cereri directe la serverul nostru, timpul primului cuvânt al modelului.
- `concurent_11oct.log`: măsurătoarea concurentului (+40 359 060 003): 2,78 s program, 1,70 s prețuri, 3,10 s loc liber, 1,78 s la revedere.

## 12 octombrie: agentul nostru pe LiveKit (varianta C), făcut și testat
Codul agentului e în `recepta-api`, ramura `voice-livekit` (marcaj `receptio-voice-livekit-2026-10-12`); linia Vapi e pe `main`.
- `lk_sim.py <eticheta> [număr]`: apelant simulat prin LiveKit (fără telefon). Cheamă agentul într-o cameră, pune aceleași 4 întrebări și măsoară pauza; `QUIET=0.7` pune întrebarea următoare imediat ce tace ea. Agentul trebuie să ruleze (`.venv-phone/bin/python -m app.channels.phone.agent dev` în `~/recepta/api`).
- Rezultat în simulator: program/prețuri 2,0–2,4 s, „o clipă” la agendă imediat și răspunsul la ~2 s, la revedere ~2 s. La telefon (număr SUA +1 240 251 8147) Alexandru a auzit 3–4 s: „tot un căcat”.
- Unde se duce timpul la telefon: ~0,5 s până se decide că a terminat clientul, 1,1–1,5 s Claude Haiku până la prima propoziție (primul cuvânt ~0,75 s în cel mai bun caz, de pe Mac), ~0,15 s vocea, restul drumul telefon (RO) ↔ număr SUA ↔ LiveKit ↔ Mac.
