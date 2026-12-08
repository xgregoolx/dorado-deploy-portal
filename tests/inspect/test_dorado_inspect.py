"""Tests hors ligne sur les sorties réelles d'une Dorado 3000 V6 en 6.1.8.SPH50 (capturées le 29/10/2026).

Lancer depuis la racine du portail :  python3 -m unittest discover -s tests/inspect -v
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "app"))

from dorado_inspect import parse, render_report
from dorado_inspect.cli import ReplayCli, classify
from dorado_inspect.engine import pass_rate, run_inspection
from dorado_inspect.model import CheckResult, ItemMeta, ItemOutcome, Status

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "dorado3000v6_6.1.8")
# Capture complète du 29/10/2026 15:39 (inspection réelle, 71 checks), et la baie paire HyperMetro.
FULL = os.path.join(os.path.dirname(__file__), "fixtures", "dorado3000v6_6.1.8_full")
PEER = os.path.join(os.path.dirname(__file__), "fixtures", "dorado3000v6_6.1.8_peer")
# Sorties des commandes des items 6.0.x–6.1.7, capturées sur la même baie (versions simulées).
LEGACY = os.path.join(os.path.dirname(__file__), "fixtures", "dorado3000v6_legacy_cmds")


def outcome(status):
    meta = ItemMeta("x", "hardware", "low", None, [], "", False)
    return ItemOutcome(meta, CheckResult(status), implemented=True)


class FakeRest:
    def __init__(self):
        self.calls = 0

    def finish_quality_inspect(self):
        self.calls += 1
        return True, 200, {"result": {"code": 0}}


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.cli = ReplayCli(FIX)

    def test_horizontal_fan(self):
        rows = parse.horizontal(self.cli.run("show fan").text)
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["ID"], "CTE0.A.FAN0")
        self.assertEqual(rows[0]["Health Status"], "Normal")

    def test_vertical_controllers(self):
        rows = [r for r in parse.vertical(self.cli.run("show controller general").text) if r.get("Controller")]
        self.assertEqual([r["Controller"] for r in rows], ["0A", "0B"])
        self.assertEqual(rows[0]["CPU Usage(%)"], "6")

    def test_no_record(self):
        self.assertTrue(parse.no_record(self.cli.run("show bond_port").text))


class ClassifyTest(unittest.TestCase):
    def test_incorrect_command_is_nocheck(self):
        self.assertEqual(classify("x", "Error: The command is incorrect.").status, Status.NOCHECK)

    def test_caret_is_nocheck(self):
        self.assertEqual(classify("x", "show foo\n     ^\nError: The command is incorrect.").status, Status.NOCHECK)

    def test_not_supported(self):
        self.assertEqual(classify("x", "The device does not support this function.").status, Status.NOSUPPORT)


class PassRateTest(unittest.TestCase):
    def test_rule(self):
        outs = [outcome(Status.PASS), outcome(Status.WARNING), outcome(Status.NOSUPPORT),
                outcome(Status.DISABLED), outcome(Status.NOCHECK)]
        # 4 applicables, 1 bloquant -> floor(75)
        self.assertEqual(pass_rate(outs), 75)
        self.assertEqual(pass_rate([outcome(Status.PASS), outcome(Status.WARNING), outcome(Status.DISABLED)]), 100)


class InspectionTest(unittest.TestCase):
    def test_real_array_outputs(self):
        insp = run_inspection(ReplayCli(FIX), "10.0.10.101", mode="replay")
        self.assertEqual(insp.device.version, "6.1.8")
        self.assertEqual(insp.device.hotpatch, "SPH50")
        self.assertEqual(insp.device.model, "OceanStor Dorado 3000 V6")
        by_id = {o.meta.id: o.result.status for o in insp.outcomes}
        self.assertEqual(by_id["alarm_major"], Status.NOTPASS)
        self.assertEqual(by_id["service_license"], Status.NOTPASS)
        for item in ("hardware_controller", "hardware_bbu", "hardware_port_iscsi", "software_version_system"):
            self.assertEqual(by_id[item], Status.PASS, item)
        self.assertEqual(by_id["bureau_manulycheck"], Status.DISABLED)
        self.assertEqual(by_id["software_force_write_back_switch"], Status.DISABLED)  # 6.0.0.* seulement
        self.assertLess(insp.pass_rate, 100)

    def test_finish_not_sent_below_100(self):
        rest = FakeRest()
        insp = run_inspection(ReplayCli(FIX), "h", rest=rest, finish=True, mode="replay")
        self.assertEqual(rest.calls, 0)
        self.assertFalse(insp.finish.sent)

    def test_finish_sent_at_100(self):
        rest = FakeRest()
        insp = run_inspection(ReplayCli(FIX), "h", rest=rest, finish=True, mode="replay",
                              only=["hardware_controller", "hardware_bbu", "bureau_manulycheck"])
        self.assertEqual(insp.pass_rate, 100)
        self.assertEqual(rest.calls, 1)
        self.assertTrue(insp.finish.success)

    def test_fault_detected(self):
        tmp = tempfile.mkdtemp()
        try:
            d = os.path.join(tmp, "cli")
            shutil.copytree(FIX, d)
            p = os.path.join(d, "12_show_power_supply.txt")
            with open(p, encoding="utf-8") as f:
                txt = f.read()
            with open(p, "w", encoding="utf-8") as f:
                f.write(txt.replace("CTE0.PSU1  Normal ", "CTE0.PSU1  Fault  ", 1))
            insp = run_inspection(ReplayCli(d), "h", mode="replay", only=["hardware_power_supply"])
            self.assertEqual(insp.outcomes[0].result.status, Status.NOTPASS)
            self.assertIn("CTE0.PSU1", insp.outcomes[0].result.message)
        finally:
            shutil.rmtree(tmp)

    def test_to_dict_is_json(self):
        import json
        insp = run_inspection(ReplayCli(FIX), "10.0.10.101", mode="replay")
        data = json.loads(json.dumps(insp.to_dict(with_evidence=True)))
        self.assertEqual(data["pass_rate"], insp.pass_rate)
        self.assertFalse(data["passed"])
        self.assertEqual(len(data["items"]), 90)
        major = next(i for i in data["items"] if i["id"] == "alarm_major")
        self.assertTrue(major["blocking"])
        self.assertEqual(major["evidence"][0]["command"], "show alarm level=major number=10")

    def test_report_renders(self):
        insp = run_inspection(ReplayCli(FIX), "10.0.10.101", mode="replay")
        html = render_report(insp)
        self.assertIn("2102353YTFTUN5910003", html)
        self.assertIn("A Port Is Disconnected", html)
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))


def _patched(src, name_part, old, new):
    """Copie d'une fixture avec une sortie modifiée (injection de panne)."""
    tmp = tempfile.mkdtemp()
    d = os.path.join(tmp, "cli")
    shutil.copytree(src, d)
    name = next(f for f in sorted(os.listdir(d)) if f.endswith(name_part + ".txt"))
    path = os.path.join(d, name)
    with open(path, encoding="utf-8") as f:
        txt = f.read()
    assert old in txt, (name, old)
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt.replace(old, new, 1))
    return tmp, d


class FullCoverageTest(unittest.TestCase):
    """Les 71 items applicables en 6.1.8 sont implémentés et rejouent l'inspection réelle."""

    def test_all_applicable_implemented(self):
        insp = run_inspection(ReplayCli(FULL), "10.0.10.101", mode="replay")
        missing = [o.meta.id for o in insp.active if not o.implemented]
        self.assertEqual(missing, [])
        self.assertEqual(len(insp.active), 71)

    def test_replay_matches_live(self):
        insp = run_inspection(ReplayCli(FULL), "10.0.10.101", mode="replay")
        by_id = {o.meta.id: o.result.status for o in insp.outcomes}
        # Seul vrai défaut de la baie de lab : licence temporaire.
        self.assertEqual([o.meta.id for o in insp.blocking if o.meta.id != "software_cache_water"], ["service_license"])
        self.assertEqual(by_id["software_cache_water"], Status.NOCHECK)  # REST absent en rejeu
        self.assertEqual(by_id["hypermetro_quorum_consistence_bureau"], Status.WARNING)  # baie paire non ajoutée
        self.assertEqual(by_id["alarm_isUserDelUrgAlarm_bureau"], Status.WARNING)
        for item in ("hardware_port_bit_error", "hardware_disk_usage_ratio", "software_HotPatchVersion_bureau",
                     "service_cli_cert_expire_check", "service_hypermetro", "service_hypermetro_quorum_link",
                     "service_hypermetro_remote_replication_link_doradov6", "software_controller_link_redundant",
                     "service_cachePartitionFaultPage", "software_eam_check_cable"):
            self.assertEqual(by_id[item], Status.PASS, item)

    def test_peer_makes_consistency_checks_run(self):
        insp = run_inspection(ReplayCli(FULL), "10.0.10.101", mode="replay", peers=[ReplayCli(PEER)])
        self.assertEqual(insp.peers, ["2102353YTFTUN5910004"])
        quorum = next(o for o in insp.outcomes if o.meta.id == "hypermetro_quorum_consistence_bureau")
        self.assertEqual(quorum.result.status, Status.PASS)
        self.assertTrue(any(e.command.startswith("[baie 2102353YTFTUN5910004]") for e in quorum.result.evidence))

    def test_quorum_link_down_fails(self):
        tmp, d = _patched(FULL, "show_quorum_server_link_general", "256      Link Up ", "256      Link Down")
        try:
            insp = run_inspection(ReplayCli(d), "h", mode="replay", only=["service_hypermetro"])
            self.assertEqual(insp.outcomes[0].result.status, Status.NOTPASS)
            self.assertIn("256", insp.outcomes[0].result.message)
        finally:
            shutil.rmtree(tmp)

    def test_certificate_expiring_soon_fails(self):
        tmp, d = _patched(FULL, "show_certificate_general_type_hypermetro_arbitration_detail_yes",
                          "Expire Time                : 2036-10-12", "Expire Time                : 2027-01-15")
        try:
            insp = run_inspection(ReplayCli(d), "h", mode="replay", only=["service_cli_cert_expire_check"])
            self.assertEqual(insp.outcomes[0].result.status, Status.NOTPASS)
            self.assertIn("hypermetro_arbitration", insp.outcomes[0].result.message)
        finally:
            shutil.rmtree(tmp)

    def test_old_hotpatch_blocks(self):
        tmp, d = _patched(FULL, "show_upgrade_package", "SPH50", "SPH30")
        try:
            insp = run_inspection(ReplayCli(d), "h", mode="replay", only=["software_HotPatchVersion_bureau"])
            self.assertEqual(insp.outcomes[0].result.status, Status.NOTPASS)
            self.assertIn("SPH50", insp.outcomes[0].result.message)
        finally:
            shutil.rmtree(tmp)

    def test_cancel(self):
        from dorado_inspect.engine import InspectionCancelled
        with self.assertRaises(InspectionCancelled):
            run_inspection(ReplayCli(FULL), "h", mode="replay", cancelled=lambda: True)


def _as_version(version, hotpatch):
    """FULL + LEGACY, avec la version de la baie remplacée (6.1.8.SPH50 -> version.hotpatch)."""
    tmp = tempfile.mkdtemp()
    d = os.path.join(tmp, "cli")
    shutil.copytree(FULL, d)
    for name in os.listdir(LEGACY):
        shutil.copy(os.path.join(LEGACY, name), os.path.join(d, "9" + name))
    full = version + ("." + hotpatch if hotpatch else "")
    for name in os.listdir(d):
        path = os.path.join(d, name)
        with open(path, encoding="utf-8") as f:
            txt = f.read()
        if name.endswith(("show_upgrade_package.txt", "show_system_general.txt")):
            txt = txt.replace("6.1.8.SPH50", full).replace("6.1.8 ", version + " " * (6 - len(version) + 1))
            txt = txt.replace("SPH50", (hotpatch or "--").ljust(5))
            with open(path, "w", encoding="utf-8") as f:
                f.write(txt)
    return tmp, d


class LegacyVersionsTest(unittest.TestCase):
    """Items réservés à 6.0.x–6.1.7 : tous implémentés, rejoués avec une version simulée."""

    def run_as(self, version, hotpatch="", only=None):
        tmp, d = _as_version(version, hotpatch)
        self.addCleanup(shutil.rmtree, tmp)
        return run_inspection(ReplayCli(d), "h", mode="replay", only=only)

    def test_all_items_implemented_on_older_versions(self):
        for version, hp in (("6.0.0", "SPH1"), ("6.0.1", ""), ("6.1.0", ""), ("6.1.5", "SPH20")):
            insp = self.run_as(version, hp)
            self.assertEqual(insp.device.version, version)
            self.assertEqual([o.meta.id for o in insp.active if not o.implemented], [], version)

    def test_daemon_process_checked_on_6_1_7(self):
        insp = self.run_as("6.1.7", "SPH12", only=["software_daemon_process"])
        self.assertEqual(insp.outcomes[0].result.status, Status.PASS)

    def test_daemon_missing_fails(self):
        tmp, d = _as_version("6.1.5", "")
        self.addCleanup(shutil.rmtree, tmp)
        path = os.path.join(d, next(f for f in os.listdir(d) if f.endswith("ps_C_daemon.txt")))
        with open(path, encoding="utf-8") as f:
            first = f.readline()
        with open(path, "w", encoding="utf-8") as f:
            f.write(first + "    PID TTY          TIME CMD\n")
        insp = run_inspection(ReplayCli(d), "h", mode="replay", only=["software_daemon_process"])
        self.assertEqual(insp.outcomes[0].result.status, Status.NOTPASS)

    def test_hypermetro_and_replication_licences_on_600(self):
        # DRD1 a les licences HyperMetro (63) et HyperReplication (24) : bloquant en 6.0.0 < SPH6.
        insp = self.run_as("6.0.0", "SPH1", only=["service_check_if_create_rep_in"])
        self.assertEqual(insp.outcomes[0].result.status, Status.NOTPASS)
        insp = self.run_as("6.0.0", "SPH6", only=["service_check_if_create_rep_in"])
        self.assertEqual(insp.outcomes[0].result.status, Status.PASS)


if __name__ == "__main__":
    unittest.main()
