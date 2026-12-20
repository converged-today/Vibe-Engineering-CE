import type {SurfaceModel} from "./ModalViewport";

export type DesignRecord = {
  id:string; revision:"R05"; base_sha256:string; rib_mm:number;
  volume_mm3:number; design_mass_kg:number; native_sha256:string; step_sha256:string;
  material_revision:string; status:"draft"|"published"; draft_id?:string;
};
export type Precheck = {
  sha256:string; revision:"R05"; nodes:number; elements:number; fixed_nodes:number; midpoints:number;
  min_sicn:number; min_det_jac:number; mesh_volume_delta_percent:number; inp_sha256:string;
  design_mass_kg:number; material:{E_MPa:number;nu:number;rho_kg_m3:number;rho_t_mm3:number};
  units:string; loads:string; constraints:string;
};
export type IterationState = {
  validation?:import("./validation").ValidationData;
  version:number; phase:"base"|"editing"|"draft"|"published"|"adopted"|"preparing"|"prepared"|"confirmed"|"running"|"completed"|"failed";
  base:{revision:"R04";native_sha256:string;step_sha256:string;design_mass_kg:number;volume_mm3:number;run_id:string;frequencies_hz:number[]};
  draft:DesignRecord|null; release:DesignRecord|null;
  adopted:boolean; review:Precheck|null; reviewer:string|null;
  result:{run_id:string;frequencies_hz:number[];nodes:number;elements:number;revision:"R05"}|null;
  error:string|null;
  failure_stage?:string|null; unverified?:boolean;
  trace?:{proposal_id:string;version:number;release_id:string;draft_id:string;material_revision:string;
    native_sha256:string;step_sha256:string;review_sha256:string;attempt:string;job_id:string;ticket_id:string|null;
    run_id:string|null;simulated:boolean;log_tail:string;hashes:Record<string,string>};
  events:{action:string;time:string;message:string}[];
};
export type IterationAction = "edit"|"discard"|"publish"|"adopt"|"prepare"|"confirm"|"run"|"retry";
export type IterationProps = {
  state:IterationState;
  // 按当前 version 操作。edit 传 {rib_mm:5}，confirm 传 {reviewer:string,checklist:string[]}。
  // 其他动作不需参数，控制器自动绑定 draft_id/release_id 和复核摘要。
  act:(action:IterationAction,payload?:Record<string,unknown>)=>Promise<void>;
  onHome:()=>void;onCAD:()=>void;onCAE:()=>void;onCompare:()=>void;
  // CAD 显示最新设计，CAE 采用后才换为 R05。completed 时 CAE 含六阶场。
  model:SurfaceModel|null; busy:boolean; error:string;
};
export const reviewKeys = ["units","materials","loads","constraints","mesh_quality","conversion"] as const;
