// 公開デモ用：/api/* への fetch を、ブラウザ内の Python（Pyodide）で処理する。
// app.js より先に読み込む。window.localApi があると、app.js は fetch の代わりにこれを使う。
// Python のコード（app/*.py）は FastAPI 版と同じもの。入力も写真もブラウザの外に出ない。

(() => {
  const PY_HOME = "/home/pyodide/kaigo";
  let bridge = null;

  /** Pyodide と app/*.py を読み込む（1回だけ）。 */
  function boot() {
    bridge ??= (async () => {
      const started = performance.now();
      const { loadPyodide } = await import("/pyodide/pyodide.mjs");
      const py = await loadPyodide({ indexURL: "/pyodide/" });
      await py.loadPackage(["pydantic"]);
      const zip = await (await fetch("/py/app.zip")).arrayBuffer();
      py.unpackArchive(zip, "zip", { extractDir: PY_HOME });
      py.runPython(`import sys; sys.path.insert(0, "${PY_HOME}")`);
      const mod = py.pyimport("app.web_bridge");
      window.localApiBootMs = Math.round(performance.now() - started);
      return mod;
    })();
    return bridge;
  }

  /**
   * fetch と同じ形（Response）で返す。
   * @param {string} path  /api/chat など
   * @param {string|FormData|undefined} body  JSON の文字列、または /api/ocr の FormData
   */
  window.localApi = async (path, body) => {
    const mod = await boot();
    let out;
    if (body instanceof FormData) {
      const file = body.get("file");
      // null は Python で JsNull になるので、画像がないときは undefined（Python の None）を渡す
      const image = file instanceof File ? new Uint8Array(await file.arrayBuffer()) : undefined;
      const form = { slot: body.get("slot") ?? "", sample_id: body.get("sample_id") ?? "" };
      out = mod.handle(path, "", form, image, file instanceof File ? file.type : "");
    } else {
      out = mod.handle(path, body ?? "");
    }
    const [status, type, text] = out.toJs();
    out.destroy();
    return new Response(text, { status, headers: { "Content-Type": type } });
  };

  // 画面の準備と並行して読み込みを始める
  boot();
})();
