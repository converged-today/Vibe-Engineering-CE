import { useLayoutEffect, useMemo, useRef, useState } from "react";
import "./ModalViewport.css";

export type Camera = { yaw: number; pitch: number; zoom: number; pan?: [number, number] };
type Inspection = {
  // 逐三角形着色。两个相邻面即使共用全部边角点也不会相互染色。
  marks: Uint8Array;
  section?: [number, number, number, number];
  pan: boolean;
  onPick?: (triangle: number) => void;
  onHover?: (triangle: number) => void;
};
export type SurfaceModel = {
  // scripts/m0_view.py 的外表面。三角形和支承引用行号，首列才是求解器节点号。
  points: number[][];
  // 自带网格按自身包围盒适配视口。归档端盖保留原有相机和标注坐标。
  frame?: { center: number[]; scale: number };
  triangles: number[][];
  supports: Record<string, number[]>;
  fields: { mode: number; vectors: number[][] }[];
};

type Props = {
  model: SurfaceModel;
  mode: number;
  camera: Camera;
  onCamera: (camera: Camera) => void;
  wire: boolean;
  anchors: boolean;
  hole: string;
  scale: number;
  onHole: (hole: string) => void;
  legend?: boolean;
  inspection?: Inspection;
};

const clamp = (x: number, min: number, max: number) => Math.min(max, Math.max(min, x));
const stride = 8; // xyz、相对位移、孔壁编号、三条特征边的位标志。

// 只为几何预览描绘大折角边，保持网格和位移场原样。位 i 对应顶点 i 的对边。
function featureEdges(model:SurfaceModel) {
  const {points,triangles}=model;
  const masks=new Uint8Array(triangles.length);
  const pending=new Map<number, {face:number;bit:number;normal:number[]}>();
  triangles.forEach((tri,face)=>{
    const [a,b,c]=tri.map(i=>points[i]);
    const ux=b[1]-a[1],uy=b[2]-a[2],uz=b[3]-a[3];
    const vx=c[1]-a[1],vy=c[2]-a[2],vz=c[3]-a[3];
    const n=[uy*vz-uz*vy,uz*vx-ux*vz,ux*vy-uy*vx];
    const length=Math.hypot(...n);
    const normal=n.map(value=>value/length);
    for(let i=0;i<3;i++){
      const p=tri[(i+1)%3],q=tri[(i+2)%3];
      const key=Math.min(p,q)*points.length+Math.max(p,q);
      const other=pending.get(key);
      if(!other) pending.set(key,{face,bit:1<<i,normal});
      else {
        const dot=normal.reduce((sum,value,j)=>sum+value*other.normal[j],0);
        if(Math.abs(dot)<.7){
          masks[face]|=1<<i;
          masks[other.face]|=other.bit;
        }
        pending.delete(key);
      }
    }
  });
  return masks;
}

function buildSurface(model: SurfaceModel, mode: number) {
  const { points, triangles, supports } = model;
  const {center, scale: fit} = model.frame ?? {center:[0,0,6], scale:1};
  const vectors = mode ? model.fields.find(f => f.mode === mode)?.vectors : undefined;
  if (mode && (!vectors || vectors.length !== points.length ||
    vectors.some(v => v.length !== 3 || !v.every(Number.isFinite)))) return null;

  const holes = Object.keys(supports);
  const nodeHole = new Uint16Array(points.length);
  holes.forEach((h, i) => {
    for (const node of supports[h]) nodeHole[node] = i + 1;
  });
  const data = new Float32Array(triangles.length * 3 * stride);
  const edges = mode === 0 ? featureEdges(model) : null;
  let offset = 0;
  for (const [face, tri] of triangles.entries()) {
    const wall = nodeHole[tri[0]];
    const id = wall === nodeHole[tri[1]] && wall === nodeHole[tri[2]] ? wall : 0;
    for (const i of tri) {
      const [, x, y, z] = points[i];
      data[offset++] = (x - center[0]) * fit;
      data[offset++] = (y - center[1]) * fit;
      data[offset++] = (z - center[2]) * fit;
      data[offset++] = vectors?.[i][0] ?? 0;
      data[offset++] = vectors?.[i][1] ?? 0;
      data[offset++] = vectors?.[i][2] ?? 0;
      data[offset++] = id;
      data[offset++] = edges?.[face] ?? 0;
    }
  }
  return { data, holes, vectors };
}

// 与 m0_view.html 同一正交投影。矩阵按列排，屏幕 Y 轴向上，Z 正方向朝观察者。
function rotation({ yaw, pitch }: Camera) {
  const c = Math.cos(yaw), s = Math.sin(yaw), a = Math.cos(pitch), b = Math.sin(pitch);
  return [c, s * a, -s * b, -s, c * a, -c * b, 0, b, a];
}

type Frame = {
  matrix: number[];
  radius: number;
  offsetX: number;
  offsetY: number;
  section?: Inspection["section"];
  inspect: boolean;
  scale: number;
  field: boolean;
  wire: number;
  anchors: boolean;
  selected: number;
};

const vertexShader = `#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec3 displacement;
layout(location=2) in vec2 support;
uniform mat3 view;
uniform vec2 extent;
uniform vec2 offset;
uniform vec4 section;
uniform float scale;
out float cut;
out vec3 xyz;
out vec3 bary;
out float value;
flat out float wall;
flat out vec3 outline;
void main() {
  xyz = view * (position + displacement * scale);
  gl_Position = vec4(xyz.xy * extent + offset, -xyz.z / 128.0, 1.0);
  cut = dot(section, vec4(position, 1.0));
  value = length(displacement);
  wall = support.x;
  int bits = int(support.y);
  outline = vec3(bits & 1, (bits >> 1) & 1, (bits >> 2) & 1);
  bary = vec3(0.0);
  bary[gl_VertexID % 3] = 1.0;
}`;

const fragmentShader = `#version 300 es
precision highp float;
in float cut;
in vec3 xyz;
in vec3 bary;
in float value;
flat in float wall;
flat in vec3 outline;
uniform bool field;
uniform bool inspect;
uniform bool anchors;
uniform float selected;
uniform float wire;
out vec4 color;
vec3 ramp(float t) {
  float v = clamp(t, 0.0, 1.0) * 3.0;
  if (v < 1.0) return mix(vec3(36,68,172), vec3(0,182,191), v);
  if (v < 2.0) return mix(vec3(0,182,191), vec3(246,207,60), v - 1.0);
  return mix(vec3(246,207,60), vec3(197,45,38), v - 2.0);
}
void main() {
  if (cut > 0.0) discard;
  vec3 normal = normalize(cross(dFdx(xyz), dFdy(xyz)));
  float light = dot(normal, vec3(-.35,.35,.86));
  vec3 rgb = field ? ramp(value) : vec3(190,207,222);
  if (anchors && wall > 0.0)
    rgb = wall == selected ? vec3(255,143,50) : vec3(15,177,153);
  if (inspect && wall > 0.0)
    rgb = wall == 2.0 ? vec3(39,136,238) : vec3(255,166,54);
  rgb *= field ? .82 + .18 * light : .65 + .35 * light;
  if (wire > 0.0 || !field) {
    vec3 edge = smoothstep(vec3(0), fwidth(bary) * (wire>0.0 ? wire : .92), bary);
    if (wire==0.0) edge = mix(vec3(1),edge,outline);
    rgb = mix(vec3(37,65,82), rgb, .48 + .52 * min(min(edge.x, edge.y), edge.z));
  }
  color = vec4(rgb / 255.0, 1.0);
}`;

function gpuRenderer(gl: WebGL2RenderingContext) {
  const program = gl.createProgram()!;
  for (const [kind, source] of [[gl.VERTEX_SHADER, vertexShader], [gl.FRAGMENT_SHADER, fragmentShader]] as const) {
    const shader = gl.createShader(kind)!;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    return null;
  }
  gl.useProgram(program);
  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  [3, 3, 2].forEach((size, i) => {
    gl.enableVertexAttribArray(i);
    gl.vertexAttribPointer(i, size, gl.FLOAT, false, stride * 4, i * 12);
  });
  gl.enable(gl.DEPTH_TEST);
  const loc = (name: string) => gl.getUniformLocation(program, name);
  const view = loc("view"), extent = loc("extent"), scale = loc("scale"), wire = loc("wire");
  const anchors = loc("anchors"), field = loc("field"), selected = loc("selected");
  const offset = loc("offset"), section = loc("section"), inspect = loc("inspect");
  let uploaded: Float32Array | undefined;
  return {
    draw(data: Float32Array, f: Frame) {
      if (data !== uploaded) {
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
        uploaded = data;
      }
      const { drawingBufferWidth: w, drawingBufferHeight: h } = gl;
      gl.viewport(0, 0, w, h);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.uniformMatrix3fv(view, false, f.matrix);
      gl.uniform2f(extent, f.radius * 2 / w, f.radius * 2 / h);
      gl.uniform2f(offset, 2 * f.offsetX / w, -2 * f.offsetY / h);
      gl.uniform4fv(section, f.section ?? [0,0,0,0]);
      gl.uniform1i(inspect, Number(f.inspect));
      gl.uniform1f(scale, f.scale);
      gl.uniform1f(wire, f.wire);
      gl.uniform1i(anchors, Number(f.anchors));
      gl.uniform1i(field, Number(f.field));
      gl.uniform1f(selected, f.selected);
      gl.drawArrays(gl.TRIANGLES, 0, data.length / stride);
    },
    dispose() {
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
    },
  };
}

function clipped(data: Float32Array, start: number, u: number, v: number, section: NonNullable<Inspection["section"]>) {
  let dist = section[3];
  for (let j = 0; j < 3; j++) {
    const i = start + j;
    dist += section[j] * ((1-u-v) * data[i] + u * data[i+stride] + v * data[i+2*stride]);
  }
  return dist > 0;
}

// STEP 网格在未变形坐标下拾取。与两种渲染器共用顶点、正交投影与剖切平面。
// 只比较鼠标所在像素处的插值深度，不能按面心或距节点的远近猜测。
function pickTriangle(data: Float32Array, m: number[], x: number, y: number, section: Inspection["section"]) {
  let best = -Infinity, hit = -1;
  const p = new Float64Array(9);
  for (let start=0; start<data.length; start+=3*stride) {
    for (let j=0; j<3; j++) {
      const i=start+j*stride, a=data[i], b=data[i+1], c=data[i+2];
      p[j]=m[0]*a+m[3]*b+m[6]*c;
      p[j+3]=m[1]*a+m[4]*b+m[7]*c;
      p[j+6]=m[2]*a+m[5]*b+m[8]*c;
    }
    const ax=p[1]-p[0], ay=p[4]-p[3], bx=p[2]-p[0], by=p[5]-p[3];
    const area=ax*by-ay*bx;
    if (!area) continue;
    const u=((x-p[0])*by-(y-p[3])*bx)/area, v=(ax*(y-p[3])-ay*(x-p[0]))/area;
    if (u<0 || v<0 || u+v>1 || (section && clipped(data,start,u,v,section))) continue;
    const depth=(1-u-v)*p[6]+u*p[7]+v*p[8];
    if (depth>best) {
      best=depth;
      hit=start/(3*stride);
    }
  }
  return hit;
}

// 无 WebGL 的本机使用同样的正交投影、逐像素深度和振幅插值，避免按面心排序时穿面。
const colors = [[36, 68, 172], [0, 182, 191], [246, 207, 60], [197, 45, 38]];
const steel = [190, 207, 222], fixed = [15, 177, 153], active = [255, 143, 50];
const picked = [39,136,238], hovered = [255,166,54];
const ink = [37, 65, 82];
function softwareRenderer(ctx: CanvasRenderingContext2D) {
  let image: ImageData, depth: Float32Array;
  return {
    draw(data: Float32Array, f: Frame) {
      const { width: w, height: h } = ctx.canvas;
      if (!image || image.width !== w || image.height !== h) {
        image = ctx.createImageData(w, h);
        depth = new Float32Array(w * h);
      }
      depth.fill(-Infinity);
      image.data.fill(0);
      const p = new Float64Array(12), m = f.matrix;
      for (let start = 0; start < data.length; start += 3 * stride) {
        for (let n = 0; n < 3; n++) {
          const i = start + n * stride;
          const dx = data[i + 3], dy = data[i + 4], dz = data[i + 5];
          const x = data[i] + dx * f.scale, y = data[i + 1] + dy * f.scale, z = data[i + 2] + dz * f.scale;
          p[n] = w / 2 + f.offsetX + f.radius * (m[0] * x + m[3] * y + m[6] * z);
          p[n + 3] = h / 2 + f.offsetY - f.radius * (m[1] * x + m[4] * y + m[7] * z);
          p[n + 6] = f.radius * (m[2] * x + m[5] * y + m[8] * z);
          p[n + 9] = Math.hypot(dx, dy, dz);
        }
        const [x0, x1, x2, y0, y1, y2, z0, z1, z2, v0, v1, v2] = p;
        const ax = x1 - x0, ay = y1 - y0, az = z1 - z0;
        const bx = x2 - x0, by = y2 - y0, bz = z2 - z0;
        const nx = ay * bz - az * by, ny = az * bx - ax * bz, area = ax * by - ay * bx;
        if (Math.abs(area) < 1e-8) continue;
        const light = Math.sign(area) * (.86 * area - .35 * nx - .35 * ny) / Math.hypot(nx, ny, area);
        const shade = f.field ? .82 + .18 * light : .65 + .35 * light;
        const wall = data[start + 6];
        const base = f.inspect && wall ? (wall === 2 ? picked : hovered)
          : f.anchors && wall ? (wall === f.selected ? active : fixed) : f.field ? null : steel;
        const left = Math.max(0, Math.floor(Math.min(x0, x1, x2)));
        const right = Math.min(w, Math.ceil(Math.max(x0, x1, x2)));
        const top = Math.max(0, Math.floor(Math.min(y0, y1, y2)));
        const bottom = Math.min(h, Math.ceil(Math.max(y0, y1, y2)));
        const bits = f.wire ? 7 : data[start+7];
        const unit = (f.wire || .92) / Math.abs(area);
        const wa = unit * (Math.abs(bx) + Math.abs(by)), wb = unit * (Math.abs(ax) + Math.abs(ay));
        const wc = unit * (Math.abs(bx - ax) + Math.abs(by - ay));
        for (let y = top; y < bottom; y++) {
          for (let x = left; x < right; x++) {
            const u = ((x + .5 - x0) * by - (y + .5 - y0) * bx) / area;
            const v = (ax * (y + .5 - y0) - ay * (x + .5 - x0)) / area;
            const t = 1 - u - v;
            if (u < 0 || v < 0 || t < 0) continue;
            if (f.section && clipped(data, start, u, v, f.section)) continue;
            const pixel = y * w + x, z = z0 + az * u + bz * v;
            if (z <= depth[pixel]) continue;
            depth[pixel] = z;
            const value = clamp((v0 * t + v1 * u + v2 * v) * 3, 0, 3);
            const index = Math.min(2, Math.floor(value));
            const a = colors[index], b = colors[index + 1];
            const line = bits ? .52 * Math.max(0, 1 - Math.min(
              bits & 2 ? u / wa : 1, bits & 4 ? v / wb : 1, bits & 1 ? t / wc : 1
            )) : 0;
            for (let c = 0; c < 3; c++) {
              const rgb = base ? base[c] : a[c] + (b[c] - a[c]) * (value - index);
              image.data[pixel * 4 + c] = rgb * shade * (1 - line) + ink[c] * line;
            }
            image.data[pixel * 4 + 3] = 255;
          }
        }
      }
      ctx.putImageData(image, 0, 0);
    },
    dispose() {},
  };
}

function Axes({ matrix }: { matrix: number[] }) {
  const axes = ["X", "Y", "Z"].map((name, i) => ({
    name, x: matrix[i * 3], y: -matrix[i * 3 + 1], z: matrix[i * 3 + 2],
    color: ["#cf4850", "#27965e", "#3563df"][i],
  }));
  return (
    <svg className="mv-axes" viewBox="-43 -43 86 86" aria-label="视角坐标轴" role="img">
      {axes.sort((a, b) => a.z - b.z).map(({ name, x, y, z, color }) => (
        <g key={name} fill={color}>
          <line x1={-9 * x} y1={-9 * y} x2={x * 27} y2={y * 27} stroke={color} strokeWidth="1.6" />
          <circle cx={x * 27} cy={y * 27} r="2.5" />
          <text x={Math.abs(z) > .98 ? -10 : x * 35} y={Math.abs(z) > .98 ? 10 : y * 35}
            textAnchor="middle" dominantBaseline="central">{name}</text>
        </g>
      ))}
      <circle r="3" fill="#516380" />
    </svg>
  );
}

type LabelsProps = Pick<Props, "model" | "hole" | "scale" | "onHole" | "legend"> & {
  width: number; height: number; radius: number; matrix: number[]; vectors?: number[][];
};
function Labels({ width, height, matrix: m, radius, vectors, model, scale, hole, onHole, legend }: LabelsProps) {
  const labels: { name: string; x: number; y: number; tx: number; ty: number }[] = [];
  for (const [name, nodes] of Object.entries(model.supports)) {
    // 在当前可见一端的孔口取中心。支承来自本次网格，不能按编号假定孔位顺序。
    const rim = nodes.filter(i => Math.abs(model.points[i][3] - (m[8] >= 0 ? 6 : 0)) < .0001);
    if (!rim.length) continue;
    let u = 0, v = 0, radialY = 0;
    for (const i of rim) {
      const point = model.points[i], d = vectors?.[i];
      const x = point[1] + (d?.[0] ?? 0) * scale;
      const y = point[2] + (d?.[1] ?? 0) * scale;
      const z = point[3] + (d?.[2] ?? 0) * scale - 6;
      u += m[0] * x + m[3] * y + m[6] * z;
      v -= m[1] * x + m[4] * y + m[7] * z;
      radialY += m[0] * y - m[3] * x;
    }
    const dx = u * radius / rim.length, dy = v * radius / rim.length;
    const x = width / 2 + dx, y = height / 2 + dy;
    if (x < 0 || x > width || y < 0 || y > height) continue;
    const gap = clamp(radius * 15, 28, 56);
    const length = Math.max(1, Math.hypot(dx, dy));
    let tx = clamp(x + gap * dx / length, 22, width - 22);
    // 接近侧视时按俯视下的前后位置错开两排标注，给顶栏与底部缩放控件留空。
    const side = Math.max(0, 1 - Math.abs(m[8]) * 2);
    const lift = side * clamp(radialY / (rim.length * 20), -1, 1) * Math.sign(m[8]);
    const top = Math.min(height * .27, tx < 176 ? 86 : tx > width - 226 ? 56 : 18);
    const foot = legend && vectors && tx > width - 156 ? 79 : tx < 90 ? 88 : 61;
    const bottom = height - Math.min(height * .35, foot);
    const target = clamp(y + gap * (dy / length - lift), top, bottom);
    if (Math.abs(target - y) < 18 && Math.abs(tx - x) < 30) {
      tx = clamp(x + (x > width - 57 || (dx < 0 && x > 57) ? -35 : 35), 22, width - 22);
    }
    const ty = [0, 24, -24, 48, -48, 72, -72].map(d => target + d).find(t =>
      t >= top && t <= bottom && !labels.some(l => Math.abs(tx - l.tx) < 40 && Math.abs(t - l.ty) < 23)
    ) ?? target;
    labels.push({ name, x, y, tx, ty });
  }
  return (
    <>
      <svg className="mv-leaders" aria-hidden="true">
        {labels.map(({ name, x, y, tx, ty }) => (
          <g key={name} color={hole === name ? "#b25109" : "#007565"}>
            <line x1={x} y1={y} x2={tx} y2={ty} stroke="white" strokeWidth="2.5" />
            <line x1={x} y1={y} x2={tx} y2={ty} stroke="currentColor" strokeWidth="1.25" />
            <circle cx={x} cy={y} r="2.5" stroke="white" fill="currentColor" />
          </g>
        ))}
      </svg>
      {labels.map(({ name, tx, ty }) => (
        <button key={name} type="button" className="mv-hole" style={{ left: tx, top: ty }}
          aria-pressed={hole === name} onClick={() => onHole(name)}>{name}</button>
      ))}
    </>
  );
}

export default function ModalViewport({
  model, mode, camera, onCamera, wire, anchors, hole, scale, onHole, legend = true, inspection,
}: Props) {
  const surface = useMemo(() => buildSurface(model, mode), [model, mode]);
  const marks = inspection?.marks;
  const data = useMemo(() => {
    if (!surface || !marks) return surface?.data;
    const copy = surface.data.slice();
    for (let i=0; i<marks.length; i++) {
      const start = i*3*stride+6;
      copy[start] = copy[start+stride] = copy[start+2*stride] = marks[i];
    }
    return copy;
  }, [surface,marks]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<ReturnType<typeof gpuRenderer>>(null);
  const drag = useRef<{
    x: number; y: number; id: number; initial: Camera; pan: boolean; moved: boolean; click: boolean
  } | null>(null);
  const pending = useRef(0);
  const cancelHover = () => cancelAnimationFrame(pending.current);
  const [software, setSoftware] = useState(false);
  const [{ width, height }, setSize] = useState({ width: 0, height: 0 });
  const matrix = useMemo(() => rotation(camera), [camera.yaw, camera.pitch]);
  const size = Math.min(width,height);
  const radius = size * camera.zoom / 141;
  const [panX,panY] = camera.pan ?? [0,0];
  const inspect = !!inspection, section = inspection?.section, onHover = inspection?.onHover;
  const selected = surface ? surface.holes.indexOf(hole) + 1 : 0;
  const ready = !!surface;

  useLayoutEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const fallback = () => setSoftware(true);
    const gl = software ? null : element.getContext("webgl2", { alpha: true, antialias: true });
    renderer.current = gl ? gpuRenderer(gl) : null;
    if (!renderer.current) {
      if (!software) return fallback();
      renderer.current = softwareRenderer(element.getContext("2d")!);
    }
    const resize = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    const observer = new ResizeObserver(resize);
    resize();
    observer.observe(element);
    element.addEventListener("webglcontextlost", fallback);
    return () => {
      cancelHover();
      drag.current = null;
      observer.disconnect();
      element.removeEventListener("webglcontextlost", fallback);
      renderer.current?.dispose();
      renderer.current = null;
    };
  }, [software, ready]);

  useLayoutEffect(() => {
    const element = canvas.current;
    if (!element || !surface || !data || !width || !height) return;
    const dpr = Math.min(window.devicePixelRatio, 2);
    const w = Math.round(width * dpr), h = Math.round(height * dpr);
    if (element.width !== w || element.height !== h) {
      element.width = w;
      element.height = h;
    }
    renderer.current?.draw(data, {
      radius: radius * dpr, matrix, scale, wire: wire ? .83 * dpr : 0,
      offsetX: panX*size*dpr, offsetY: panY*size*dpr, section, inspect,
      anchors, selected, field: !!surface.vectors,
    });
  }, [software, width, height, data, surface, radius, matrix, scale, wire, anchors, selected,
      size, panX, panY, section, inspect]);

  useLayoutEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const zoom = (event: WheelEvent) => {
      event.preventDefault();
      if (inspect && size) {
        cancelHover();
        onHover?.(-1);
        const rect = element.getBoundingClientRect();
        const x=(event.clientX-rect.x-rect.width/2)/size, y=(event.clientY-rect.y-rect.height/2)/size;
        const delta = clamp(event.deltaY*(event.deltaMode?16:1)*.00145,-.35,.35);
        const zoom = clamp(camera.zoom*Math.exp(-delta),.18,12);
        onCamera({...camera,zoom,pan:[x-(x-panX)*zoom/camera.zoom,y-(y-panY)*zoom/camera.zoom]});
        return;
      }
      const factor = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? height : 1;
      onCamera({ ...camera, zoom: clamp(camera.zoom * Math.exp(-event.deltaY * factor * .001), .6, 4) });
    };
    element.addEventListener("wheel", zoom, { passive: false });
    return () => element.removeEventListener("wheel", zoom);
  }, [software, ready, camera, onCamera, height, size, inspect, onHover, panX, panY]);

  function hit(clientX:number, clientY:number) {
    const element=canvas.current;
    if (!element || !data || !radius) return -1;
    const rect=element.getBoundingClientRect();
    // 与后备光栅器取相同的设备像素中心，缩放和高 DPI 下仍对应同一面。
    const dpr=Math.min(window.devicePixelRatio,2);
    const x=Math.floor((clientX-rect.x)*element.width/rect.width)+.5;
    const y=Math.floor((clientY-rect.y)*element.height/rect.height)+.5;
    if (x<0 || y<0 || x>=element.width || y>=element.height) return -1;
    return pickTriangle(data,matrix,(x-element.width/2-panX*size*dpr)/(radius*dpr),
      (element.height/2+panY*size*dpr-y)/(radius*dpr),section);
  }

  if (!surface) return <div className="mv-error" role="alert">第 {mode} 阶振型数据缺失或与网格不符</div>;
  return (
    <div className="mv-root">
      <canvas key={software ? "software" : "gpu"} ref={canvas} className="mv-canvas"
        aria-label={mode ? `第 ${mode} 阶归一化振型` : "实际网格，坐标单位 mm"}
        tabIndex={inspection?.onPick ? 0 : undefined}
        onPointerDown={e => {
          if (drag.current || !e.isPrimary || (e.button!==0 && !(inspect && e.button===1))) return;
          if (inspect) {
            e.preventDefault();
            cancelHover();
            e.currentTarget.focus({preventScroll:true});
          }
          e.currentTarget.setPointerCapture(e.pointerId);
          drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, initial: camera, moved:false,
            pan: inspect && (e.ctrlKey || e.metaKey || e.button===1 || !!inspection?.pan),
            click: e.button===0 && !inspection?.pan };
        }}
        onLostPointerCapture={e => { if (drag.current?.id===e.pointerId) drag.current = null; }}
        onPointerCancel={e => { if (drag.current?.id===e.pointerId) drag.current = null; }}
        onPointerLeave={() => { cancelHover(); onHover?.(-1); }}
        onPointerUp={e => {
          const d=drag.current;
          if (!d || d.id!==e.pointerId) return;
          drag.current=null;
          if (d.click && !d.moved && inspection?.onPick && Math.hypot(e.clientX-d.x,e.clientY-d.y)<4) {
            onHover?.(-1);
            const triangle=hit(e.clientX,e.clientY);
            if (triangle>=0) inspection.onPick(triangle);
          }
        }}
        onPointerMove={e => {
          const d = drag.current;
          if (!d && onHover && !inspection?.pan && e.pointerType!=="touch") {
            cancelHover();
            const {clientX,clientY}=e;
            pending.current=requestAnimationFrame(()=>onHover(hit(clientX,clientY)));
          }
          if (d?.id !== e.pointerId) return;
          const dx=e.clientX-d.x, dy=e.clientY-d.y;
          if (inspect && !d.moved && dx*dx+dy*dy<16) return;
          if (!d.moved) onHover?.(-1);
          d.moved=true;
          if (d.pan && size) {
            const [x,y]=d.initial.pan??[0,0];
            onCamera({...camera,pan:[x+dx/size,y+dy/size]});
            return;
          }
          const speed=inspect ? .009 : .012;
          onCamera({
            ...camera,
            yaw: d.initial.yaw + dx*speed,
            pitch: d.initial.pitch + dy*speed,
          });
        }}
      />
      {anchors && !model.frame && width > 0 && <Labels {...{ model, width, height, matrix, radius, scale, hole, onHole, legend }}
        vectors={surface.vectors} />}
      <Axes matrix={matrix} />
      {mode > 0 && legend && (
        <div className="mv-legend">
          相对振幅<span className="mv-unit">（无量纲）</span>
          <div className="mv-ramp" />
          <div className="mv-ticks"><span>0</span><span>0.5</span><span>1.0</span></div>
        </div>
      )}
    </div>
  );
}
