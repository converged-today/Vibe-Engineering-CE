import type {IterationState, Precheck} from "./iteration";
import type {Model} from "./modalData";

export type Condition = "eight" | "four";
export type Source = {run_id:string; review_sha256:string; inp_sha256:string; hz:number; simulated:boolean};
export type Sources = {
  proposal_id:string;release_id:string;base_id:string;base_mass_kg:number;mass_kg:number;
  material_revision:string;step_sha256:string;native_sha256:string;
  eight:Source|null;four:Source|null;
};
export type Metric = {
  required:boolean; status:"missing"|"candidate"|"returned"|"passed"|"failed";
  value_hz:number|null;margin_hz:number|null;run_id:string|null;
};
export type Decision = {
  limit_hz:number;four_required:boolean;metrics:Record<Condition,Metric>;
  mass:{part_kg:number;part_limit_kg:number;part_margin_kg:number;others_kg:number;total_kg:number;
    total_limit_kg:number;total_margin_kg:number;passed:boolean};
  worst:Condition|null;blockers:string[];can_approve:boolean;can_merge:boolean;
  stage:"open"|"returned"|"approved"|"merged";simulated:boolean;
};
export type DecisionEvent = {
  seq:number;time:string;action:string;args:Record<string,unknown>;sources:Sources;decision:Decision;
  activity?:{actor:string;source:"local_account"|"automation";before:number;after:number;metric?:"first_frequency";unit?:"Hz"};
  receipt?:string;
};
export type Four = {
  phase:"idle"|"preparing"|"prepared"|"confirming"|"confirmed"|"running"|"completed"|"failed";
  review:Precheck|null;reviewer:string|null;result:IterationState["result"];trace?:IterationState["trace"];
  error:string|null;attempt:string|null;
};
export type ConditionPairing = {
  run8:string;run4:string;nodes:number;mac_matrix:number[][];
  pairs:{mode8:number;mode4:number|null;mac:number|null;delta_hz:number|null;status:string}[];
};
export type ValidationData = {id:string;version:number;head:string;sources:Sources;decision:Decision;
  events:DecisionEvent[];four:Four;eight:IterationState};
export type ValidationPage = "decision"|"conditions"|"four";
export type ValidationProps = {
  readOnly?:boolean;
  data:ValidationData;eight:Model|null;four:Model|null;pairing?:ConditionPairing|null;
  busy:boolean;error:string;act:(action:string,args?:Record<string,unknown>)=>Promise<void>;
  open:(page:"Flow"|"CAD05"|"R05"|ValidationPage)=>void;page:ValidationPage;
};
