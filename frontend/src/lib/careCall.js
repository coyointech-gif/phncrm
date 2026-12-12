import { useCallback, useEffect, useRef, useState } from "react";

const ICE = [{ urls: ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"] }];

// Browser-to-browser call over polling signalling. role: "doctor" (makes the offer) | "patient" (answers).
export function useCareCall({ api, base, role, enabled = true }) {
  const [info, setInfo] = useState(null);
  const [chat, setChat] = useState([]);
  const [state, setState] = useState("idle"); // idle | ringing | connecting | live | ended
  const [audioOnly, setAudioOnly] = useState(false);
  const [muted, setMuted] = useState(false);
  const [weak, setWeak] = useState(false);
  const [local, setLocal] = useState(null);
  const [remote, setRemote] = useState(null);
  const pc = useRef(null), stream = useRef(null), since = useRef(0), first = useRef(true);
  const pendingIce = useRef([]), startSeq = useRef(0), pendingOffer = useRef(null);
  const send = useCallback((kind, data = {}) => api.post(`${base}/signal`, { kind, data }).catch(() => {}), [api, base]);

  const getMedia = useCallback(async (audio) => {
    if (stream.current) return stream.current;
    const s = await navigator.mediaDevices.getUserMedia({ audio: true, video: audio ? false : { facingMode: "user" } });
    stream.current = s; setLocal(s);
    return s;
  }, []);

  const makePc = useCallback((s) => {
    if (pc.current) pc.current.close();
    const p = new RTCPeerConnection({ iceServers: ICE });
    s.getTracks().forEach((t) => p.addTrack(t, s));
    p.onicecandidate = (e) => e.candidate && send("ice", e.candidate.toJSON());
    p.ontrack = (e) => setRemote(e.streams[0]);
    p.onconnectionstatechange = () => {
      if (p.connectionState === "connected") setState("live");
      if (["failed", "disconnected"].includes(p.connectionState)) setWeak(true);
    };
    pc.current = p; pendingIce.current = [];
    return p;
  }, [send]);

  const answer = useCallback(async (sdp) => {
    const s = await getMedia(audioOnly);
    const p = makePc(s);
    setState("connecting");
    await p.setRemoteDescription(sdp);
    for (const c of pendingIce.current) await p.addIceCandidate(c).catch(() => {});
    pendingIce.current = [];
    const a = await p.createAnswer();
    await p.setLocalDescription(a);
    send("answer", { type: a.type, sdp: a.sdp });
  }, [getMedia, makePc, send, audioOnly]);

  const handle = useCallback(async (sig) => {
    if (sig.kind === "offer" && role === "patient") {
      if (!stream.current) { pendingOffer.current = sig.data; setState("ringing"); return; }
      await answer(sig.data);
    } else if (sig.kind === "answer" && role === "doctor" && pc.current && sig.seq >= startSeq.current) {
      await pc.current.setRemoteDescription(sig.data).catch(() => {});
      for (const c of pendingIce.current) await pc.current.addIceCandidate(c).catch(() => {});
      pendingIce.current = [];
    } else if (sig.kind === "ice") {
      if (role === "doctor" && sig.seq < startSeq.current) return;
      if (pc.current?.remoteDescription) await pc.current.addIceCandidate(sig.data).catch(() => {});
      else pendingIce.current.push(sig.data);
    } else if (sig.kind === "end") {
      pc.current?.close(); pc.current = null; setRemote(null); setState("ended");
    }
  }, [role, answer]);

  useEffect(() => {
    if (!enabled) return undefined;
    let alive = true;
    const tick = async () => {
      try {
        const { data } = await api.get(`${base}?since=${since.current}`);
        if (!alive) return;
        setInfo(data);
        if (data.chat?.length) setChat((c) => [...c, ...data.chat.filter((m) => !c.some((x) => x.id === m.id))]);
        let sigs = data.signals || [];
        if (first.current) {
          first.current = false;
          if (role === "doctor") sigs = [];
          else {
            const i = sigs.map((x) => x.kind).lastIndexOf("offer"), e = sigs.map((x) => x.kind).lastIndexOf("end");
            sigs = i > e ? sigs.slice(i) : [];
          }
        }
        for (const s of sigs) await handle(s);
        since.current = data.now;
      } catch { /* keep polling */ }
    };
    tick();
    const id = setInterval(tick, 1500);
    return () => { alive = false; clearInterval(id); };
  }, [api, base, role, enabled, handle]);

  useEffect(() => { // weak-network watch → suggest audio only
    if (state !== "live") return undefined;
    const id = setInterval(async () => {
      const st = await pc.current?.getStats().catch(() => null);
      st?.forEach((r) => {
        if (r.type === "candidate-pair" && r.nominated && r.availableOutgoingBitrate && r.availableOutgoingBitrate < 150000) setWeak(true);
      });
    }, 5000);
    return () => clearInterval(id);
  }, [state]);

  useEffect(() => () => { pc.current?.close(); stream.current?.getTracks().forEach((t) => t.stop()); }, []);

  const start = useCallback(async (audio = false) => { // doctor
    setAudioOnly(audio);
    const s = await getMedia(audio);
    const p = makePc(s);
    startSeq.current = Date.now() / 1000 - 1;
    setState("connecting");
    const o = await p.createOffer();
    await p.setLocalDescription(o);
    await send("offer", { type: o.type, sdp: o.sdp, audio });
  }, [getMedia, makePc, send]);

  const join = useCallback(async () => { // patient
    await getMedia(audioOnly);
    if (pendingOffer.current) { const o = pendingOffer.current; pendingOffer.current = null; await answer(o); }
    else setState("waiting");
  }, [getMedia, answer, audioOnly]);

  const toggleAudioOnly = () => {
    const v = !audioOnly; setAudioOnly(v);
    stream.current?.getVideoTracks().forEach((t) => { t.enabled = !v; });
    send("mode", { audio_only: v });
  };
  const toggleMute = () => {
    const v = !muted; setMuted(v);
    stream.current?.getAudioTracks().forEach((t) => { t.enabled = !v; });
  };
  const switchCamera = async () => {
    const cur = stream.current?.getVideoTracks()[0];
    if (!cur || !pc.current) return;
    const facing = cur.getSettings().facingMode === "user" ? "environment" : "user";
    const ns = await navigator.mediaDevices.getUserMedia({ video: { facingMode: facing } }).catch(() => null);
    const nt = ns?.getVideoTracks()[0];
    if (!nt) return;
    const sender = pc.current.getSenders().find((x) => x.track?.kind === "video");
    await sender?.replaceTrack(nt);
    stream.current.removeTrack(cur); cur.stop(); stream.current.addTrack(nt);
    setLocal(new MediaStream(stream.current.getTracks()));
  };
  const end = async () => {
    await send("end");
    pc.current?.close(); pc.current = null; setRemote(null); setState("ended");
    stream.current?.getTracks().forEach((t) => t.stop()); stream.current = null; setLocal(null);
  };
  const say = async (text) => { const { data } = await api.post(`${base}/chat`, { text }); setChat((c) => [...c, data]); };
  const share = async (file) => {
    const fd = new FormData(); fd.append("file", file);
    const { data } = await api.post(`${base}/file`, fd, { headers: { "Content-Type": "multipart/form-data" } });
    setChat((c) => [...c, data]);
  };
  return { info, chat, state, audioOnly, muted, weak, local, remote, start, join, end, say, share, toggleAudioOnly, toggleMute, switchCamera, setWeak };
}
