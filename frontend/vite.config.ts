import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

export default defineConfig(({ mode }) => ({
  plugins: [react(), workbenchAssets()],
  cacheDir: mode === "e2e-failed" ? "node_modules/.vite-failed" : undefined,
  build: { license: { fileName: "frontend-licenses.md" } },
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": {
        changeOrigin: false,
        target: mode === "e2e-failed"
          ? "http://127.0.0.1:18783"
          : mode === "e2e" ? "http://127.0.0.1:18765" : "http://127.0.0.1:8765",
      },
    },
  },
}));

// 源码模式仍能直接加载原始示例。只有 V1 生产构建拆出本机预览图和只读手册。
const encode = new TextEncoder();
function unpack(data: string) {
  const raw = atob(data);
  if (!raw || btoa(raw) !== data) throw Error("工作台内置资料的 Base64 无效。");
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

async function digest(content: string | Uint8Array) {
  const bytes = typeof content === "string" ? encode.encode(content) : new Uint8Array(content);
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const hex = Array.from(hash, n => n.toString(16).padStart(2, "0")).join("");
  return { hex, integrity: "sha256-" + btoa(String.fromCharCode(...hash)) };
}

function workbenchAssets(): Plugin {
  let base = "/";
  return {
    name: "ve-workbench-assets",
    apply: "build",
    enforce: "pre",
    configResolved(config) {
      base = config.base;
    },
    async transform(code, id) {
      if (id.endsWith("/src/v1/assets.js")) {
        const data = code.trim().match(/^window\.VE_ASSETS=(\{.*\});?$/s);
        if (!data) throw Error("无法识别内置预览图集合。");
        const images: Record<string, string> = JSON.parse(data[1]);
        for (const [name, url] of Object.entries(images)) {
          const parts = url.match(/^data:image\/(png|webp);base64,(.+)$/);
          if (!parts || !/^[a-z0-9_-]+$/i.test(name)) throw Error("无法识别预览图 " + name);
          const source = unpack(parts[2]);
          const fileName = "assets/ve-preview-" + name + "-" + (await digest(source)).hex + "." + parts[1];
          this.emitFile({ type: "asset", fileName, source });
          images[name] = base + fileName;
        }
        return "window.VE_ASSETS=" + JSON.stringify(images) + ";";
      }
      if (id.endsWith("/src/v1/cae.js")) {
        if (/^const handbook27=null$/m.test(code)) return;
        const match = code.match(/const handbook27="([a-zA-Z0-9+/=]+)"/);
        if (!match) throw Error("无法识别内置 CAE 手册。");
        const source = unpack(match[1]);
        const { hex, integrity } = await digest(source);
        // 将现有手册作为字节保存，不生成可直接导航的同源 HTML。
        const fileName = "assets/ve-handbook-" + hex + ".bin";
        this.emitFile({ type: "asset", fileName, source });
        const resource = JSON.stringify({ url: base + fileName, integrity });
        return code.replace(match[0], () => "const handbook27=" + resource);
      }
    },
    generateBundle: {
      order: "post",
      async handler(_, bundle) {
        const index = bundle["index.html"];
        if (index?.type !== "asset" || typeof index.source !== "string" ||
            !index.source.includes('id="shell"')) return;
        // 只登记这次编译实际产出的分块、图像和数据，不枚举 dist 中的历史文件。
        const assets: Record<string, string> = {};
        for (const name of Object.keys(bundle).sort()) {
          if (!name.startsWith("assets/") || name.endsWith(".map")) continue;
          const item = bundle[name];
          assets[name] = (await digest(item.type === "chunk" ? item.code : item.source)).hex;
        }
        const source = JSON.stringify({ schema: 1, assets });
        const hash = (await digest(source)).hex;
        this.emitFile({ type: "asset", fileName: "ve-build.json", source });
        index.source = index.source.replace("</head>", '  <meta name="ve-build" content="' + hash + '" />\n  </head>');
      },
    },
  };
}
