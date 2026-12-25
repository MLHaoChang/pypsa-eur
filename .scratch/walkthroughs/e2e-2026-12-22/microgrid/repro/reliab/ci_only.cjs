var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);
var ci_only_exports = {};
__export(ci_only_exports, {
  loleCi: () => loleCi
});
module.exports = __toCommonJS(ci_only_exports);
var import_fs = require("fs");
function loleCi(report) {
  const ci = report?.sections?.certification?.payload?.lole_ci;
  return Array.isArray(ci) && ci.length === 2 && ci.every((v) => typeof v === "number" && Number.isFinite(v)) ? [ci[0], ci[1]] : null;
}
const r = JSON.parse((0, import_fs.readFileSync)("/tmp/claude-0/s/544671803912/scratchpad/rev-reliab/site.json", "utf8")).report;
const p = r.sections.certification.payload;
console.log(">> loleCi(report) =", JSON.stringify(loleCi(r)), "beside mc_lole_h =", r.mc_lole_h, "h/yr; horizon_years", p.horizon_years);
// Annotate the CommonJS export names for ESM import in node:
0 && (module.exports = {
  loleCi
});
