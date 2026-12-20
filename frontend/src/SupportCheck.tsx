import { useId, useState } from "react";
import {
  Check, CircleMinus, ListChecks, LocateFixed, PencilLine, RotateCcw, TriangleAlert,
} from "lucide-react";
import "./SupportCheck.css";

type Binding = { node_count: number; side_count: number; cad_faces: number[] };
type Props = {
  revision: "R04" | "R05";
  runId: string;
  holes: Record<string, Binding>;
  onLocate: (hole: string) => void;
};

const positions = ["H01", "H02", "H03", "H04", "H05", "H06", "H07", "H08"];
const positive = (n: number) => Number.isSafeInteger(n) && n > 0;

// 按安装位置计数。一个孔可以拆成多个面，同一个面不能重复指派。
function incomplete(holes: Props["holes"]) {
  const faces = positions.flatMap(id => holes[id]?.cad_faces ?? []);
  return positions.filter(id => {
    const h = holes[id];
    return !h || !positive(h.node_count) || !positive(h.side_count) ||
      !Array.isArray(h.cad_faces) || !h.cad_faces.length ||
      h.cad_faces.some(face => !positive(face) || faces.indexOf(face) !== faces.lastIndexOf(face));
  });
}

export default function SupportCheck(props: Props) {
  // 视口定位可能重绘父级。只在换版、换运行或绑定资料改变时丢弃草稿。
  const bindings = positions.map(id => {
    const h = props.holes[id];
    return [h?.node_count, h?.side_count, h?.cad_faces];
  });
  const key = JSON.stringify([props.revision, props.runId, bindings]);
  return <Draft key={key} {...props} />;
}

function Draft({ revision, runId, holes, onLocate }: Props) {
  const id = useId();
  const [draft, setDraft] = useState<{ removed: boolean; checked: boolean } | null>(null);
  const unavailable = incomplete(holes);
  const h04 = unavailable.includes("H04") ? null : holes.H04;
  const coverage = positions.length - unavailable.length - Number(draft?.removed ?? false);
  const complete = coverage === positions.length;

  return (
    <div className="sc-root">
      <div className="sc-row">
        {draft && <strong>本地草稿</strong>}
        <button
          type="button"
          className={draft ? "sc-cancel" : "sc-open"}
          aria-expanded={!!draft}
          aria-controls={draft ? id : undefined}
          onClick={() => setDraft(draft ? null : { removed: false, checked: false })}
        >
          {draft ? "取消" : <><PencilLine aria-hidden />试改支承</>}
        </button>
      </div>
      {draft && (
        <div className="sc-draft" id={id} role="group" aria-label="本地支承草稿">
          <div className="sc-source">{revision} · {runId} · 冻结输入不变</div>
          <div className="sc-row" aria-live="polite">
            支承指派
            <strong className={complete ? "sc-count" : "sc-gap"}>{coverage}/8</strong>
          </div>
          <ul className="sc-positions" aria-label="草稿孔位">
            {positions.map(hole => {
              const invalid = unavailable.includes(hole);
              const removed = draft.removed && hole === "H04";
              const state = invalid ? "绑定待核对" : removed ? "未指派" : "已指派";
              return (
                <li key={hole} className={invalid || removed ? "sc-missing" : "sc-bound"}
                  aria-label={hole + " " + state} title={state}>
                  {invalid ? <TriangleAlert aria-hidden /> : removed ? <CircleMinus aria-hidden /> : <Check aria-hidden />}
                  {hole}
                </li>
              );
            })}
          </ul>
          {h04 && (
            <div className="sc-source">
              H04 原绑定 · {h04.cad_faces.length} 个 CAD 面<br />
              {h04.side_count} 个单元侧 · {h04.node_count} 个节点
            </div>
          )}
          {unavailable.length > 0 && (
            <div className="sc-gap">
              {unavailable.join("、")} 原绑定待核对。请检查 CAD 面、单元侧和节点记录。
            </div>
          )}
          <div className="sc-actions">
            {h04 && (
              <button type="button" className="sc-toggle"
                onClick={() => setDraft({ removed: !draft.removed, checked: false })}>
                {draft.removed
                  ? <><RotateCcw aria-hidden />恢复 H04</>
                  : <><CircleMinus aria-hidden />移去 H04</>}
              </button>
            )}
            <button type="button" className="sc-check"
              onClick={() => setDraft({ ...draft, checked: true })}>
              <ListChecks aria-hidden />预检查
            </button>
          </div>
          {draft.checked && (
            <div className={complete ? "sc-ok" : "sc-warning"} role="status">
              {complete ? <Check aria-hidden /> : <TriangleAlert aria-hidden />}
              {draft.removed ? (
                <>
                  <span>未指派 H04，请补齐</span>
                  <button type="button" className="sc-locate" onClick={() => onLocate("H04")}>
                    <LocateFixed aria-hidden />定位
                  </button>
                </>
              ) : complete ? "八孔支承指派完整" : "原绑定不完整，无法确认八孔覆盖"}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
