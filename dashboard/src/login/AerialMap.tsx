import { useEffect, useRef } from "react";

// A hawk's-eye contour map. Every 15 seconds one service fails, the hawk locks on, a person
// approves the fix, and it recovers. Decorative only: it is hidden from screen readers.
const SERVICES: [string, number, number][] = [
  ["gateway", 0.18, 0.22], ["auth", 0.3, 0.62], ["orders-svc", 0.34, 0.4], ["payments-svc", 0.5, 0.3],
  ["search", 0.14, 0.7], ["cart", 0.46, 0.62], ["db-primary", 0.58, 0.48], ["cdn", 0.62, 0.18],
];
const LOOP = 15, CELL = 18;
const RED = "#e0364f", GRN = "#3fb27f", BG = "#0b141d";
const MONO = '11px "IBM Plex Mono", ui-monospace, monospace';

const height = (x: number, y: number, t: number) =>
  Math.sin(x * 0.21 + t * 0.12) + Math.sin(y * 0.27 - t * 0.09) + Math.sin((x + y) * 0.13 + t * 0.06)
  + 0.5 * Math.sin(x * 0.45 - y * 0.38 + t * 0.1);
const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
const stage = (t: number) => (t < 2 ? 0 : t < 9.5 ? 1 : t < 12.5 ? 2 : 0); // calm, failing, fixed

function reticle(c: CanvasRenderingContext2D, x: number, y: number, r: number, col: string) {
  c.strokeStyle = col; c.lineWidth = 2;
  const k = r * 0.45;
  for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
    c.beginPath();
    c.moveTo(x + sx * r, y + sy * (r - k)); c.lineTo(x + sx * r, y + sy * r); c.lineTo(x + sx * (r - k), y + sy * r);
    c.stroke();
  }
}

function draw(c: CanvasRenderingContext2D, W: number, H: number, ms: number, still: boolean) {
  const t = still ? 8 : (ms / 1000) % LOOP, s = ms / 1000;
  c.fillStyle = BG; c.fillRect(0, 0, W, H);
  const gx = Math.ceil(W / CELL) + 1, gy = Math.ceil(H / CELL) + 1;
  const v: number[][] = [];
  for (let j = 0; j < gy; j++) { const row: number[] = []; for (let i = 0; i < gx; i++) row.push(height(i, j, s)); v.push(row); }
  for (let L = -2; L <= 2.1; L += 0.5) {
    const major = Math.abs((L * 2) % 2) < 0.01;
    c.strokeStyle = major ? "#2a4d68" : "#17293a"; c.lineWidth = major ? 1.4 : 1;
    c.beginPath();
    for (let j = 0; j < gy - 1; j++) for (let i = 0; i < gx - 1; i++) {
      const a = v[j][i], b = v[j][i + 1], d = v[j + 1][i + 1], e = v[j + 1][i];
      const p: [number, number][] = [];
      const ip = (p0: number, p1: number) => (L - p0) / (p1 - p0);
      if ((a < L) !== (b < L)) p.push([(i + ip(a, b)) * CELL, j * CELL]);
      if ((b < L) !== (d < L)) p.push([(i + 1) * CELL, (j + ip(b, d)) * CELL]);
      if ((e < L) !== (d < L)) p.push([(i + ip(e, d)) * CELL, (j + 1) * CELL]);
      if ((a < L) !== (e < L)) p.push([i * CELL, (j + ip(a, e)) * CELL]);
      if (p.length === 2) { c.moveTo(p[0][0], p[0][1]); c.lineTo(p[1][0], p[1][1]); }
      else if (p.length === 4) {
        c.moveTo(p[0][0], p[0][1]); c.lineTo(p[3][0], p[3][1]);
        c.moveTo(p[1][0], p[1][1]); c.lineTo(p[2][0], p[2][1]);
      }
    }
    c.stroke();
  }
  const st = stage(t), col = st === 2 ? GRN : RED;
  let tx = 0, ty = 0;
  c.font = MONO;
  for (const [name, fx, fy] of SERVICES) {
    const x = fx * W, y = fy * H, hot = name === "orders-svc";
    if (hot) { tx = x; ty = y; }
    c.fillStyle = hot && st === 1 ? RED : hot && st === 2 ? GRN : "#6f8da8";
    c.beginPath(); c.arc(x, y, hot ? 5 : 3.5, 0, 7); c.fill();
    c.fillStyle = "#8aa3b8"; c.fillText(name, x + 9, y + 4);
  }
  if (st) {
    const pu = (ms / 1200) % 1;
    c.strokeStyle = col; c.lineWidth = 1.5; c.globalAlpha = (1 - pu) * 0.8;
    for (let k = 0; k < 3; k++) { c.beginPath(); c.arc(tx, ty, 10 + ((pu + k / 3) % 1) * 90, 0, 7); c.stroke(); }
    c.globalAlpha = 1;
    reticle(c, tx, ty, 70 - 50 * ease(clamp((t - 2) / 1.4, 0, 1)), col);
    c.font = '500 12px "IBM Plex Mono", ui-monospace, monospace'; c.fillStyle = col;
    c.fillText(st === 2 ? "orders-svc  recovered" : "orders-svc  5xx 9.4%", tx + 26, ty - 50);
    c.font = MONO; c.fillStyle = "#9bb0c1";
    c.fillText(t < 6 ? "cause: bad_deploy 0.91" : t < 9.5 ? "waiting for a person to approve" : "rolled back to 1.2, verified", tx + 26, ty - 34);
  }
}

export function AerialMap() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current!;
    const c = cv.getContext("2d")!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let W = 0, H = 0, raf = 0;
    const size = () => {
      const d = Math.min(window.devicePixelRatio || 1, 2);
      W = window.innerWidth; H = window.innerHeight;
      cv.width = W * d; cv.height = H * d; c.setTransform(d, 0, 0, d, 0, 0);
      if (still) draw(c, W, H, 0, true);
    };
    const frame = (ms: number) => { draw(c, W, H, ms, false); raf = requestAnimationFrame(frame); };
    size();
    window.addEventListener("resize", size);
    if (!still) raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", size); };
  }, []);
  return <canvas ref={ref} className="aerial" aria-hidden="true" />;
}
