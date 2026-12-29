// Run the installed offline demo, or pass --stdin to inspect one compact CLI result.
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

function offlineDemo() {
  const child = spawnSync(process.env.TOWNHALL_PYTHON || "python",
    ["-m", "townhall.cli", "demo", "--no-guest", "--json"],
    { encoding: "utf8", timeout: 15000 });
  if (child.error || child.status !== 0) throw new Error("Town Hall did not finish successfully");
  return child.stdout;
}

function describe(input) {
  const r = JSON.parse(input);
  if (r?.schema_version !== 1 || typeof r.review_complete !== "boolean") {
    throw new Error("Expected a Town Hall v1 result");
  }
  if (!r.review_complete) {
    return { status: r.status, recommendation: null, missing: r.missing_participant_ids,
      failed: r.failed_turns, synthesisFailed: r.synthesis_failed, budgetReached: r.budget_reached };
  }
  if (r.status !== "completed" || r.partial !== false || r.synthesis_failed !== false ||
      r.budget_reached !== false || r.missing_participant_ids.length || r.failed_turns.length ||
      r.critique_attempts !== r.critique_replies || typeof r.conclusion?.conclusion !== "string" ||
      !r.conclusion.conclusion.trim()) {
    throw new Error("Inconsistent review result");
  }
  return { status: r.status, recommendation: r.conclusion.conclusion,
    disagreements: r.conclusion.disagreements, nextSteps: r.conclusion.action_items };
}

try {
  const input = process.argv[2] === "--stdin" ? readFileSync(0, "utf8") : offlineDemo();
  console.log(JSON.stringify(describe(input), null, 2));
} catch {
  console.error("Could not read a valid review. Check the installation and process outcome.");
  process.exitCode = 1;
}
