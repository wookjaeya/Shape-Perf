import unittest

from fixture import (ADDR, ARRAY, F, GUARD, I, INIT, LOAD, OUT, PARAM, PHI, RET, S, STORE, STRUCT, UNKNOWN, X, XV,
                     ZEROS, Case, Mod, by_call, core_module, table_image)

ENABLED, DISABLED = 1, 2


def rows_image(*rows, extra_zero_rows=0):
    """Table GAMMA.Cfg: {pad, Mode (16 bits), Rows[]: {Name, State (16 bits), SemName, Rate, Flags (16 bits)}}."""
    elems = [STRUCT(S(n), I(st, 16), S(sem), I(rate), I(flags, 16)) for n, st, sem, rate, flags in rows]
    if extra_zero_rows:
        elems.append(ZEROS(extra_zero_rows, 40))
    return STRUCT(I(0), I(3, 16), ARRAY(len(rows) + extra_zero_rows, *elems))


STOCK = (("ALPHA.Tbl", ENABLED, "", 5, 0x8000), ("BETA.Tbl", DISABLED, "", 0, 0x8000))


class Fix:
    """An application GAMMA that reads its table GAMMA.Cfg; alpha and beta register the tables it shares."""

    def __init__(self, rows=STOCK, extra_zero_rows=0):
        self.c = Case()
        g = self.g = self.c.add(Mod("gamma"))
        g.fn("GAMMA_Main").fn("GAMMA_Init")
        g.call("GAMMA_Main", "GAMMA_Init")
        g.api("GAMMA_Main", "CFE_TBL_Register", {0: ADDR("@GAMMA_Data", F(1)), 1: S("Cfg")}, id="gamma#reg")
        h = LOAD("@GAMMA_Data", F(1), frm=[OUT("gamma#reg")])
        g.api("GAMMA_Main", "CFE_TBL_GetAddress", {0: ADDR("@GAMMA_Data", F(2)), 1: h}, id="gamma#addr")
        self.tbl = LOAD("@GAMMA_Data", F(2), frm=[INIT(I(0, 64)), OUT("gamma#addr")])
        self.c.add(table_image("gamma_cfg", "GAMMA_Cfg", "GAMMA.Cfg", rows_image(*rows, extra_zero_rows=extra_zero_rows)),
                   kind="table")
        for name in ("alpha", "beta"):
            m = self.c.add(Mod(name))
            m.fn(name.upper() + "_Main")
            m.api(name.upper() + "_Main", "CFE_TBL_Register", {0: ADDR("@D"), 1: S("Tbl")}, id=name + "#reg")
            self.c.app(name, name.upper() + "_Main", name.upper())
        self.c.add(core_module("es", "CFE_ES", "CFE_ES_TaskMain"), kind="core")
        self.c.app("gamma", "GAMMA_Main", "GAMMA")
        self.n = 0

    def mode(self):
        return LOAD(self.tbl, F(1), bits=16)

    def row(self, field, bits=None, var=None):
        return LOAD(self.tbl, F(2), XV(var) if var else X("*"), F(field), bits=bits)

    def name(self, var=None):
        # the name is the first member of a row: the path ends at the row (design.md 3.9)
        return ADDR(self.tbl, F(2), XV(var) if var else X("*"))

    def share(self, guards, key=None, caller="GAMMA_Main"):
        self.n += 1
        cid = f"gamma#share{self.n}"
        self.g.api(caller, "CFE_TBL_Share", {0: ADDR("local:H"), 1: key or self.name()}, guards=guards, id=cid)
        return cid

    def run(self, **kw):
        self.out = self.c.run(**kw)
        return self.out

    def act(self, cid, key=None):
        evs = [e for e in by_call(self.out["events"], cid) if key is None or e["resource"]["key"] == key]
        assert evs, cid
        return evs[0]["activity"]


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.f = Fix()

    def test_holds_fails_some(self):
        f = self.f
        holds = f.share([GUARD(f.mode(), "eq", I(3))])
        fails = f.share([GUARD(f.mode(), "eq", I(4))])
        not_taken = f.share([GUARD(f.mode(), "eq", I(4), taken=False)])
        some = f.share([GUARD(f.row(1, 16), "eq", I(ENABLED))])
        both = f.share([GUARD(f.mode(), "eq", I(3)), GUARD(f.mode(), "ne", I(3))])
        f.run()
        a = f.act(holds)
        self.assertEqual(a["status"], "on")
        self.assertNotIn("counts", a["guards"][0])   # a direct read of the table image rests on no counted rule
        self.assertEqual(a["basis"], "default table image GAMMA.Cfg")
        self.assertEqual([(g["verdict"], g["lhs_values"], g["rhs_values"]) for g in a["guards"]], [("holds", [3], [3])])
        self.assertEqual(a["guards"][0]["site"], {"file": "x.c", "line": 50})
        self.assertEqual(f.act(fails)["status"], "off")
        self.assertEqual(f.act(not_taken)["status"], "on")
        a = f.act(some)
        self.assertEqual(a["status"], "some")
        self.assertEqual(a["guards"][0]["lhs_values"], [ENABLED, DISABLED])
        self.assertFalse(a["correlation"]["proven"])
        # one failing configuration guard turns the event off
        self.assertEqual([g["verdict"] for g in f.act(both)["guards"]], ["holds", "fails"])
        self.assertEqual(f.act(both)["status"], "off")
        # the events keep their guards as they were
        ev = by_call(f.out["events"], fails)[0]
        self.assertEqual(ev["cond"][0]["op"], "eq")
        self.assertEqual(len(by_call(f.out["events"], fails)), 2)

    def test_width_and_sign(self):
        f = self.f
        flags = f.row(4, 16)  # 0x8000 in every row
        undecided = f.share([GUARD(flags, "lt", I(0), bits=32)])
        signed = f.share([GUARD(flags, "lt", I(0), bits=32, lext="s")])
        zero_ext = f.share([GUARD(flags, "lt", I(0), bits=32, lext="z")])
        unsigned = f.share([GUARD(flags, "gt", I(0x7FFF, 16), unsigned=True, bits=16)])
        signed16 = f.share([GUARD(flags, "gt", I(0x7FFF, 16), bits=16)])
        f.run()
        a = f.act(undecided)
        self.assertEqual((a["status"], a["guards"][0]["verdict"]), ("undecided", "undecided"))
        self.assertIn("extension", a["guards"][0]["reason"])
        self.assertEqual(f.act(signed)["status"], "on")
        self.assertEqual(f.act(zero_ext)["status"], "off")
        self.assertEqual(f.act(unsigned)["status"], "on")
        self.assertEqual(f.act(signed16)["status"], "off")

    def test_first_byte_of_a_name(self):
        f = self.f
        empty = f.share([GUARD(f.row(2, 8), "ne", I(0, 8))])  # if (Rows[i].SemName[0])
        f.run()
        a = f.act(empty)
        self.assertEqual(a["status"], "off")
        self.assertEqual(a["guards"][0]["lhs_values"], [0])
        f2 = Fix(rows=(("ALPHA.Tbl", ENABLED, "SEM_A", 5, 0), ("BETA.Tbl", DISABLED, "", 0, 0)))
        cid = f2.share([GUARD(f2.row(2, 8), "ne", I(0, 8))])
        f2.run()
        self.assertEqual(f2.act(cid)["status"], "some")
        self.assertEqual(f2.act(cid)["guards"][0]["lhs_values"], [0, ord("S")])

    def test_enum_rows_all_disabled(self):
        f = Fix(rows=(("ALPHA.Tbl", DISABLED, "", 5, 0), ("BETA.Tbl", DISABLED, "", 0, 0)), extra_zero_rows=2)
        cid = f.share([GUARD(f.row(1, 16), "eq", I(ENABLED))])
        ne = f.share([GUARD(f.row(1, 16), "ne", I(0))])
        f.run()
        a = f.act(cid)
        self.assertEqual(a["status"], "off")
        # the unused (all zero) rows are values of the guard too
        self.assertEqual(a["guards"][0]["lhs_values"], [0, DISABLED])
        self.assertEqual(f.act(ne)["status"], "some")

    def test_switch(self):
        f = self.f
        inside = f.share([GUARD(f.mode(), "eq", PHI(I(1), I(3)), switch=True)])
        default = f.share([GUARD(f.mode(), "eq", PHI(I(1), I(3)), taken=False, switch=True)])
        f.run()
        self.assertEqual(f.act(inside)["status"], "on")
        self.assertEqual(f.act(default)["status"], "off")


class RunTime(unittest.TestCase):
    def test_run_time_guards_are_left(self):
        f = Fix()
        status = RET("CFE_TBL_Register", "gamma#reg")
        counter = PHI(I(0), {"k": "binop", "op": "add", "lhs": UNKNOWN("loop-carried value"), "rhs": I(1)})
        flag = PHI(I(0), I(1))
        ptr = f.tbl
        cid = f.share([GUARD(status, "eq", I(0)), GUARD(counter, "lt", I(4)), GUARD(flag, "eq", I(1)),
                       GUARD(ptr, "ne", I(0, 64)), GUARD(PARAM("GAMMA_Main", 0), "eq", I(1))])
        mixed = f.share([GUARD(status, "eq", I(0)), GUARD(f.mode(), "eq", I(3))])
        f.run()
        a = f.act(cid)
        self.assertEqual(a["status"], "ungated")
        self.assertEqual(a["guards"], [])
        self.assertEqual(a["run_time_guards"], 5)
        ev = by_call(f.out["events"], cid)[0]
        self.assertEqual(len(ev["cond"]), 5)
        self.assertEqual(ev["cond"][0]["lhs"]["k"], "ret")
        a = f.act(mixed)
        self.assertEqual((a["status"], a["run_time_guards"], len(a["guards"])), ("on", 1, 1))
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)["activity"]
        self.assertEqual(run["guards_by_kind"]["run-time"], 6)
        self.assertEqual(run["guards_by_kind"]["configuration"], 1)
        r = run["run_time_guards_by_reason"]
        self.assertEqual(r["run-time value: return status of CFE_TBL_Register"], 2)
        self.assertEqual(r["run-time value: loop-carried value"], 1)
        self.assertEqual(r["constant chosen by control flow"], 1)
        self.assertEqual(r["run-time value: location written by CFE_TBL_GetAddress"], 1)
        self.assertEqual(run["events_by_status"]["ungated"] + run["events_by_status"]["on"], len(f.out["events"]))

    def test_other_writers(self):
        f = Fix()
        # GAMMA_Data.Mode: zero at start, copied from the table, set by a command
        # the copy is proven to run: the extractor says it runs whenever its guards hold, and it has none
        f.g.store(1, "GAMMA_Init", sure=True, line=20)
        copy = LOAD("@GAMMA_Data", F(5), bits=16, frm=[
            INIT(I(0, 16)), STORE(I(0, 8), line=10, fn="memset", scope="enclosing"),
            STORE(f.mode(), line=20, fn_in="GAMMA_Init", sid=1), STORE(I(9, 16), line=30, fn_in="GAMMA_Cmd"),
            dict(OUT("gamma#reg"), scope="maybe_enclosing")])
        cid = f.share([GUARD(copy, "eq", I(3))])
        # a location that only the program writes is program state, not configuration
        state = LOAD("@GAMMA_Data", F(6), bits=16, frm=[INIT(I(0, 16)), STORE(I(1, 16), line=40)])
        cid2 = f.share([GUARD(state, "eq", I(1))])
        f.run()
        a = f.act(cid)
        self.assertEqual(a["status"], "on")
        self.assertEqual(a["guards"][0]["lhs_values"], [3])
        # the value comes through a copy, and the two initial zeros (initializer, memset) are left out
        self.assertEqual(a["guards"][0]["counts"], {"copies_of_configuration_values_read": 1,
                                                    "initial_zero_sources_dropped": 2})
        # the command's store is listed; a writer whose extent the extractor could not bound is marked weak
        self.assertEqual(a["other_writers"][0], {"kind": "store", "site": {"file": "x.c", "line": 30}})
        self.assertEqual((a["other_writers"][1]["kind"], a["other_writers"][1]["weak"]), ("api_out", True))
        self.assertEqual(len(a["other_writers"]), 2)
        self.assertEqual(f.act(cid2)["status"], "ungated")
        f2 = Fix()
        cid = f2.share([GUARD(dict(copy, loc=copy["loc"]), "eq", I(3))])
        f2.g.store(1, "GAMMA_Init", sure=True, line=20)
        f2.run(params={"guard_initial_zero": "keep"})
        self.assertEqual(f2.act(cid)["status"], "some")
        # without a record of the copy (no proof that it ran) the initial zero stays a possible value
        f3 = Fix()
        cid = f3.share([GUARD(dict(copy, loc=copy["loc"]), "eq", I(3))])
        f3.run()
        a = f3.act(cid)
        self.assertEqual((a["status"], a["guards"][0]["lhs_values"]), ("some", [0, 3]))
        self.assertEqual(a["guards"][0]["counts"]["initial_zero_sources_kept"], 2)
        self.assertEqual(a["guards"][0]["notes"], ["the guards of the copy are not in the facts"])
        # the first version of the rule is still there as a parameter value
        f4 = Fix()
        cid = f4.share([GUARD(dict(copy, loc=copy["loc"]), "eq", I(3))])
        f4.run(params={"guard_initial_zero": "drop_when_config_source"})
        self.assertEqual(f4.act(cid)["status"], "on")


class Rows(unittest.TestCase):
    """Row correlation: the key and the guard are known to be in one row only through one index variable."""
    V = "GAMMA_Main:iv1:0:1"

    def test_same_variable_decides_each_alternative(self):
        f = Fix(extra_zero_rows=2)
        cid = f.share([GUARD(f.row(1, 16, self.V), "eq", I(ENABLED), bits=32, lext="z")], key=f.name(self.V))
        f.run()
        on, off = f.act(cid, "ALPHA.Tbl"), f.act(cid, "BETA.Tbl")
        self.assertEqual((on["status"], off["status"]), ("on", "off"))
        self.assertEqual(on["correlation"], {"proven": True, "variables": [self.V], "rows": [0], "rows_total": 1})
        self.assertEqual(off["correlation"]["rows"], [1])
        self.assertEqual((on["guards"][0]["verdict"], on["guards"][0]["lhs_values"]), ("holds", [ENABLED]))
        self.assertEqual((off["guards"][0]["verdict"], off["guards"][0]["lhs_values"]), ("fails", [DISABLED]))
        # the relation of the disabled row is off, the other one is on; both keep their level
        rel = {(r["provider"], r["consumer"]): r for r in f.out["relations"]}
        r_on, r_off = rel[("alpha#reg", cid + "/k0")], rel[("beta#reg", cid + "/k1")]
        self.assertEqual((r_on["activity"]["status"], r_off["activity"]["status"]), ("on", "off"))
        self.assertEqual(r_on["level"], r_off["level"])

    def test_without_a_common_variable_it_stays_some(self):
        f = Fix()
        no_var = f.share([GUARD(f.row(1, 16), "eq", I(ENABLED))], key=f.name())
        other_var = f.share([GUARD(f.row(1, 16, "GAMMA_Main:%7:s"), "eq", I(ENABLED))], key=f.name(self.V))
        key_only = f.share([GUARD(f.row(1, 16), "eq", I(ENABLED))], key=f.name(self.V))
        f.run()
        for cid in (no_var, other_var, key_only):
            for key in ("ALPHA.Tbl", "BETA.Tbl"):
                a = f.act(cid, key)
                self.assertEqual(a["status"], "some", cid)
                self.assertFalse(a["correlation"]["proven"])
                self.assertEqual(a["correlation"]["reason"],
                                 "no index variable is common to the key and a configuration guard")
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            corr = json.load(fh)["activity"]["correlation"]
        # counted once for each effect of a call, and once for each of its events (two key alternatives)
        why = "no index variable is common to the key and a configuration guard"
        self.assertEqual(corr["effects_not_correlated_by_reason"], {why: 3})
        self.assertEqual(corr["events_not_correlated_by_reason"], {why: 6})
        self.assertNotIn("not_correlated_by_reason", corr)

    def test_two_rows_with_one_key(self):
        # the same name in an enabled and in a disabled row: the alternative is neither on nor off
        f = Fix(rows=(("ALPHA.Tbl", ENABLED, "", 5, 0), ("ALPHA.Tbl", DISABLED, "", 0, 0), ("BETA.Tbl", ENABLED, "", 1, 0)))
        cid = f.share([GUARD(f.row(1, 16, self.V), "eq", I(ENABLED))], key=f.name(self.V))
        f.run()
        a = f.act(cid, "ALPHA.Tbl")
        self.assertEqual((a["status"], a["correlation"]["rows"], a["guards"][0]["verdict"]), ("some", [0, 1], "some"))
        self.assertEqual(f.act(cid, "BETA.Tbl")["status"], "on")

    def copy_of_rate(self, fx, var, writer_var="GAMMA_Init:iv2:0:1", dst=True, extra=(), guards=None, sure=True,
                     fn_in="GAMMA_Init"):
        """GAMMA_Data.Local[var].Rate, which GAMMA_Init copies row by row from Rows[v].Rate in a loop
        `for (v = 0; v < 2; v++)`; guards: further guards of the copying store."""
        loop = GUARD(PHI(I(0), UNKNOWN("loop-carried value")), "lt", I(2), bits=32, lvar=writer_var)
        fx.g.store(7, fn_in, guards=[loop] + list(guards or []), sure=sure, line=20)
        store = STORE(LOAD(fx.tbl, F(2), XV(writer_var), F(3), bits=32), line=20,
                      dst=[F(7), XV(writer_var, 2)] if dst else None, fn_in=fn_in, sid=7)
        return LOAD("@GAMMA_Data", F(7), XV(var, 2) if var else X("*"), bits=32,
                    frm=[INIT(I(0)), store] + list(extra))

    def test_pin_through_a_row_by_row_copy(self):
        f = Fix()
        cid = f.share([GUARD(self.copy_of_rate(f, self.V), "ne", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(f.act(cid, "ALPHA.Tbl")["status"], "on")   # Rate 5
        self.assertEqual(f.act(cid, "BETA.Tbl")["status"], "off")   # Rate 0
        self.assertEqual(f.act(cid, "ALPHA.Tbl")["guards"][0]["lhs_values"], [5])
        # a store that does not say which row it wrote gives every row's value: nothing is decided
        f2 = Fix()
        cid = f2.share([GUARD(self.copy_of_rate(f2, self.V, dst=False), "ne", I(0))], key=f2.name(self.V))
        f2.run()
        self.assertEqual(f2.act(cid, "ALPHA.Tbl")["status"], "some")
        self.assertEqual(f2.act(cid, "ALPHA.Tbl")["guards"][0]["lhs_values"], [0, 5])
        # a writer of one constant row is a writer of that row only
        f3 = Fix()
        const_row = STORE(f3.mode(), line=30, dst=[F(7), X(1)], fn_in="GAMMA_Init")
        cid = f3.share([GUARD(self.copy_of_rate(f3, self.V, extra=[const_row]), "ne", I(0))], key=f3.name(self.V))
        f3.run()
        self.assertEqual(f3.act(cid, "ALPHA.Tbl")["guards"][0]["lhs_values"], [5])
        self.assertEqual(f3.act(cid, "BETA.Tbl")["guards"][0]["lhs_values"], [0, 3])
        self.assertEqual(f3.act(cid, "BETA.Tbl")["status"], "some")

    def test_pin_through_a_bind_call(self):
        # GAMMA_Init: CFE_MSG_Init(&Local[v].Msg, Rows[v].Rate as the message ID); GAMMA_Main sends Local[w].Msg
        # under a guard on Rows[w].State
        f = Fix(rows=(("A", ENABLED, "", 0x801, 0), ("B", DISABLED, "", 0x802, 0), ("C", ENABLED, "", 0x803, 0)))
        w, v = self.V, "GAMMA_Init:iv2:0:1"
        f.g.api("GAMMA_Init", "CFE_MSG_Init", {0: ADDR("@GAMMA_Data", F(8), XV(v, 3)),
                                               1: LOAD(f.tbl, F(2), XV(v), F(3), bits=32)}, id="gamma#bind")
        f.g.api("GAMMA_Main", "CFE_SB_TransmitMsg", {0: ADDR("@GAMMA_Data", F(8), XV(w, 3))},
                guards=[GUARD(f.row(1, 16, w), "eq", I(ENABLED))], id="gamma#send")
        f.run()
        st = {e["resource"]["key"]: e["activity"]["status"] for e in by_call(f.out["events"], "gamma#send")}
        self.assertEqual(st, {str(0x801): "on", str(0x802): "off", str(0x803): "on"})

    def test_row_bound(self):
        f = Fix()
        cid = f.share([GUARD(f.row(1, 16, self.V), "eq", I(ENABLED))], key=f.name(self.V))
        f.run(params={"max_rows": 1})
        a = f.act(cid, "ALPHA.Tbl")
        self.assertEqual(a["status"], "some")
        self.assertEqual(a["correlation"]["reason"], "more rows than max_rows=1")
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)
        self.assertEqual(run["activity"]["bound_hits"]["max_rows"], 1)
        self.assertEqual(run["params"]["max_rows"], 1)

    def test_read_path_rows(self):
        from resdep.values import align_rows, read_path, strip_vars
        img = ARRAY(4, STRUCT(S("A"), I(1, 16)), STRUCT(S("B"), I(2, 16)), ZEROS(2, 8))
        path = [XV("F:iv1:0:1"), F(1)]
        ext = {}
        self.assertEqual(read_path(img, path, 16, None, True, ext)[0], [1, 2, 0])
        self.assertEqual(ext, {"F:iv1:0:1": 4})
        self.assertEqual(read_path(img, path, 16, {"F:iv1:0:1": 1}, True)[0], [2])
        self.assertEqual(read_path(img, path, 16, {"F:iv1:0:1": 3}, True)[0], [0])
        self.assertEqual(read_path(img, path, 16, {"F:iv1:0:1": 3}, False)[:2], ([], 1))
        self.assertEqual(read_path(img, path, 16, {"F:iv1:0:1": 9}, True)[0], [])
        self.assertEqual(read_path(img, path, 16, {"G:other": 1}, True)[0], [1, 2, 0])
        # one object behind a pointer is row 0 only
        one = STRUCT(S("A"), I(7, 16))
        self.assertEqual(read_path(one, path, 16, {"F:iv1:0:1": 0}, True)[0], [7])
        self.assertEqual(read_path(one, path, 16, {"F:iv1:0:1": 1}, True)[0], [])
        self.assertEqual(strip_vars({"loc": {"base": "@G", "path": path}, "from": [STORE(I(1), dst=path, fn_in="F")]}),
                         {"loc": {"base": "@G", "path": [X("*"), F(1)]}, "from": [STORE(I(1))]})
        # pins go to the variables of the writer's function at the same place of the same path shape
        dst = [F(7), XV("W:iv2:0:1"), F(1)]
        self.assertEqual(align_rows([F(7), XV("R:%3"), F(1)], {"R:%3": 2}, dst, "W"), {"W:iv2:0:1": 2})
        self.assertEqual(align_rows([F(7), X(2), F(1)], {}, dst, "W"), {"W:iv2:0:1": 2})
        self.assertEqual(align_rows([F(7), XV("R:%3"), F(1)], {}, dst, "W"), {})
        self.assertEqual(align_rows([F(7), XV("R:%3"), F(1)], {"R:%3": 2}, dst, "Other"), {})
        self.assertEqual(align_rows([F(7), XV("R:%3"), F(2)], {"R:%3": 2}, dst, "W"), {})
        self.assertEqual(align_rows([F(7), XV("R:%3")], {"R:%3": 2}, dst, "W"), {})
        self.assertIsNone(align_rows([F(7), XV("R:%3"), F(1)], {"R:%3": 2}, [F(7), X(1), F(1)], "W"))

    def test_keys_do_not_change(self):
        # index variables and writer notes are extra fields: the keys are the ones of the plain paths
        f, g = Fix(), Fix()
        a = f.share([], key=f.name(self.V))
        b = g.share([], key=g.name())
        f.run()
        g.run()
        self.assertEqual([e["resource"] for e in by_call(f.out["events"], a)],
                         [e["resource"] for e in by_call(g.out["events"], b)])


class Relations(unittest.TestCase):
    def test_combination(self):
        from resdep.infer import relation_activity as ra

        def ev(status):
            return {"activity": {"status": status, "basis": "b", "other_writers": []}}
        cases = {("on", "off"): ("off", ["consumer"]), ("off", "off"): ("off", ["provider", "consumer"]),
                 ("off", "ungated"): ("off", ["provider"]), ("ungated", "ungated"): ("ungated", ["provider", "consumer"]),
                 ("on", "ungated"): ("on", ["provider"]), ("on", "on"): ("on", ["provider", "consumer"]),
                 ("on", "some"): ("some", ["consumer"]), ("some", "undecided"): ("undecided", ["consumer"]),
                 ("ungated", "some"): ("some", ["consumer"]), ("undecided", "off"): ("off", ["consumer"])}
        for (p, c), (status, by) in cases.items():
            r = ra(ev(p), ev(c))
            self.assertEqual((r["status"], r["decided_by"]), (status, by), (p, c))
        self.assertEqual(ra(None, ev("off"))["status"], "off")
        self.assertEqual(ra({}, {})["status"], "ungated")

    def test_a_side_without_configuration_guards_confirms_nothing(self):
        # on + ungated is on only when no guard on the path of the ungated side was left unevaluated
        from resdep.infer import relation_activity as ra

        def ev(status, own=0, callers=0):
            a = {"status": status, "basis": None, "other_writers": []}
            if own:
                a["guards_not_evaluated"] = own
            if callers:
                a["callers"] = {"status": "ungated", "own_status": "ungated", "guards_not_evaluated": callers}
            return {"activity": a}
        r = ra(ev("on"), ev("ungated", own=1))
        self.assertEqual((r["status"], r["decided_by"], r["provider"], r["consumer"]),
                         ("undecided", ["consumer"], "on", "ungated"))
        self.assertEqual(r["status_reason"], "the consumer is ungated on the call path its status was taken from "
                                             "and 1 guard(s) on that path were not evaluated")
        self.assertEqual(r["guards_not_evaluated"], {"consumer": 1})
        r = ra(ev("ungated", callers=2), ev("on"))   # every caller path of the provider has such a guard
        self.assertEqual((r["status"], r["decided_by"], r["guards_not_evaluated"]),
                         ("undecided", ["provider"], {"provider": 2}))
        r = ra(ev("ungated", own=1, callers=1), ev("some"))
        self.assertEqual((r["status"], r["decided_by"], r["guards_not_evaluated"]),
                         ("undecided", ["provider"], {"provider": 2}))
        # off needs one failing guard only; a relation without configuration guards stays ungated, with the count
        r = ra(ev("off"), ev("ungated", own=1))
        self.assertEqual((r["status"], r["decided_by"], r["guards_not_evaluated"]), ("off", ["provider"], {"consumer": 1}))
        self.assertNotIn("status_reason", r)
        r = ra(ev("ungated"), ev("ungated", own=3))
        self.assertEqual((r["status"], r["guards_not_evaluated"]), ("ungated", {"consumer": 3}))
        r = ra(None, ev("ungated", own=1))
        self.assertEqual(r["status"], "ungated")
        r = ra(ev("on"), ev("ungated"))
        self.assertEqual((r["status"], r["decided_by"]), ("on", ["provider"]))
        self.assertNotIn("guards_not_evaluated", r)
        self.assertNotIn("status_reason", r)

    def test_relation_with_an_unevaluated_guard_on_the_ungated_side(self):
        # ALPHA registers its table under a guard that could not be evaluated; GAMMA shares it under a
        # configuration guard that holds
        unknown = GUARD(ADDR("@ALPHA_Data", F(3)), "ne", I(0, 64))
        for guards, want in (([unknown], "undecided"), ([], "on")):
            f = Fix()
            f.c.mods[2].api_calls[0]["guards"] = list(guards)   # alpha#reg
            cid = f.share([GUARD(f.mode(), "eq", I(3))], key=S("ALPHA.Tbl"))
            out = f.run()
            self.assertEqual(f.act(cid)["status"], "on")
            r, = [r for r in out["relations"] if (r["provider"], r["consumer"]) == ("alpha#reg", cid)]
            self.assertEqual((r["activity"]["status"], r["activity"]["provider"], r["activity"]["consumer"]),
                             (want, "ungated", "on"))
            self.assertEqual(r["level"], "required_candidate")   # the level does not look at activity
            if want == "undecided":
                self.assertEqual(r["activity"]["decided_by"], ["provider"])
                self.assertEqual(r["activity"]["guards_not_evaluated"], {"provider": 1})
                self.assertIn("the provider is ungated on the call path its status was taken from", r["activity"]["status_reason"])
                import json, os
                with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
                    irun = json.load(fh)["activity"]
                self.assertEqual(irun["relations_undecided_by_unevaluated_guards_of_an_ungated_side"], {"provider": 1})

    def test_relations_keep_level(self):
        f = Fix(rows=(("ALPHA.Tbl", DISABLED, "", 5, 0), ("BETA.Tbl", DISABLED, "", 0, 0)))
        off = f.share([GUARD(f.row(1, 16), "eq", I(ENABLED))])
        free = f.share([])
        out = f.run()
        rel = {(r["provider"], r["consumer"]): r for r in out["relations"]}
        r = rel[("alpha#reg", off + "/k0")]
        self.assertEqual((r["level"], r["activity"]["status"], r["activity"]["decided_by"]),
                         ("required_candidate", "off", ["consumer"]))
        self.assertEqual(r["activity"]["basis"], "default table image GAMMA.Cfg")
        r = rel[("alpha#reg", free + "/k0")]
        self.assertEqual((r["level"], r["activity"]["status"]), ("required_candidate", "ungated"))
        import json, os
        from resdep.report import run_report
        run_report(out["paths"]["out"])
        with open(os.path.join(out["paths"]["out"], "report.json")) as fh:
            rep = json.load(fh)
        act = rep["relations"]["activity"]
        self.assertEqual(act["status_level_layer"]["off"]["required_candidate"]["app-app"], 2)
        self.assertEqual({(o["provider"], o["consumer"]) for o in act["off"]},
                         {("alpha#reg", off + "/k0"), ("beta#reg", off + "/k1")})
        self.assertEqual(act["off"][0]["failing_guards"], ["x.c:50"])
        with open(os.path.join(out["paths"]["out"], "infer_run.json")) as fh:
            irun = json.load(fh)
        self.assertEqual(irun["activity"]["relations_by_status"]["off"], 2)



class Copies(unittest.TestCase):
    """A location that a configuration value is copied into: which writers count at the test."""
    V, W = "GAMMA_Main:iv1:0:1", "GAMMA_Init:iv2:0:1"
    ROWS = (("ALPHA.Tbl", ENABLED, "", 5, 0), ("BETA.Tbl", DISABLED, "", 5, 0))

    rate = Rows.copy_of_rate

    def state_guard(self, f, want=ENABLED):
        """`Rows[w].State == want`, a guard of the copying store in GAMMA_Init."""
        return GUARD(LOAD(f.tbl, F(2), XV(self.W), F(1), bits=16), "eq", I(want), bits=32, lext="z")

    def statuses(self, f, cid):
        return f.act(cid, "ALPHA.Tbl")["status"], f.act(cid, "BETA.Tbl")["status"]

    def test_copy_only_for_enabled_rows(self):
        # `if (Rows[v].State == ENABLED) Local[v].Rate = Rows[v].Rate;` and both rows have Rate 5:
        # the disabled row keeps its zero, so `Local[k].Rate != 0` fails there and `== 0` holds
        f = Fix(rows=self.ROWS)
        ne = f.share([GUARD(self.rate(f, self.V, guards=[self.state_guard(f)]), "ne", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, ne), ("on", "off"))
        g = f.act(ne, "BETA.Tbl")["guards"][0]
        self.assertEqual((g["verdict"], g["lhs_values"], g["counts"]["copies_excluded_by_their_guards"]),
                         ("fails", [0], 1))
        self.assertEqual(f.act(ne, "ALPHA.Tbl")["guards"][0]["counts"]["initial_zero_sources_dropped"], 1)
        f = Fix(rows=self.ROWS)
        eq = f.share([GUARD(self.rate(f, self.V, guards=[self.state_guard(f)]), "eq", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, eq), ("off", "on"))

    def test_copy_of_the_first_rows_only(self):
        # `for (v = 0; v < 1; v++) Local[v].Rate = Rows[v].Rate;`: row 1 is never copied
        f = Fix(rows=self.ROWS)
        load = self.rate(f, self.V)
        f.g.stores[-1]["guards"][0]["rhs"] = I(1)
        cid = f.share([GUARD(load, "ne", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, cid), ("on", "off"))

    def test_copy_that_is_not_proven_to_run(self):
        # the extractor could not show that the store runs whenever its guards hold (a break in the loop)
        f = Fix(rows=self.ROWS)
        cid = f.share([GUARD(self.rate(f, self.V, sure=False), "eq", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, cid), ("some", "some"))
        g = f.act(cid, "ALPHA.Tbl")["guards"][0]
        self.assertEqual((g["lhs_values"], g["counts"]["initial_zero_sources_kept"]), ([0, 5], 1))
        # a guard of the copy that is a run-time value (not the result of a call) proves nothing either
        f = Fix(rows=self.ROWS)
        rt = GUARD(PARAM("GAMMA_Init", 0), "eq", I(1))
        cid = f.share([GUARD(self.rate(f, self.V, guards=[rt]), "eq", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, cid), ("some", "some"))
        # the result test of an API call is taken to let the copy through; this is counted
        f = Fix(rows=self.ROWS)
        ok = GUARD(RET("CFE_TBL_Register", "gamma#reg"), "eq", I(0))
        cid = f.share([GUARD(self.rate(f, self.V, guards=[ok]), "eq", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, cid), ("off", "off"))
        self.assertEqual(f.act(cid, "ALPHA.Tbl")["guards"][0]["counts"]["copy_guards_on_call_results_assumed"], 1)

    def test_copy_in_the_function_of_the_test(self):
        # the copy and the test are in one function: their order is not known, the zero stays
        f = Fix(rows=self.ROWS)
        cid = f.share([GUARD(self.rate(f, self.V, writer_var=self.V, fn_in="GAMMA_Main"), "eq", I(0))],
                      key=f.name(self.V))
        f.run()
        g = f.act(cid, "ALPHA.Tbl")["guards"][0]
        self.assertEqual((g["verdict"], g["lhs_values"]), ("some", [0, 5]))
        self.assertEqual(g["notes"], ["a copy of the configuration value is in the function of the test"])

    def test_copy_guarded_by_the_tested_location(self):
        # `if (Local[k].Rate == 0) { call; Local[k].Rate = Rows[k].Rate; }` seen from another function:
        # the guard of the copy reads the location itself and decides nothing
        f = Fix(rows=self.ROWS)
        inner = LOAD("@GAMMA_Data", F(7), XV(self.W, 2), bits=32, frm=[INIT(I(0))])
        load = self.rate(f, self.V, guards=[GUARD(inner, "eq", I(0))])
        inner["from"].append(load["from"][1])
        cid = f.share([GUARD(load, "eq", I(0))], key=f.name(self.V))
        f.run()
        g = f.act(cid, "ALPHA.Tbl")["guards"][0]
        self.assertEqual((g["verdict"], g["lhs_values"]), ("some", [0, 5]))

    def test_store_before_the_test(self):
        f = Fix(rows=self.ROWS)
        f.g.store(1, "GAMMA_Init", sure=True, line=20)
        loc = dict(base="@GAMMA_Data", path=[F(5)])
        copy = STORE(f.mode(), line=20, fn_in="GAMMA_Init", sid=1)

        def load(*writers):
            return {"k": "load", "loc": loc, "bits": 16, "from": [INIT(I(0, 16)), copy] + list(writers)}
        dec = {"k": "binop", "op": "sub", "lhs": load(), "rhs": I(1, 16), "bits": 16}
        # `Count--; if (Count == 0)`: the test reads the decremented value
        same_fn = f.share([GUARD(load(STORE(dec, line=31, fn_in="GAMMA_Main")), "eq", I(0))])
        # the decrement is in another function: the value at the test is still not the copied one
        other_fn = f.share([GUARD(load(STORE(dec, line=32, fn_in="GAMMA_Tick")), "eq", I(0))])
        # a constant stored in the function of the test
        const_here = f.share([GUARD(load(STORE(I(3, 16), line=33, fn_in="GAMMA_Main")), "eq", I(3))])
        # a constant stored by a command handler: listed beside the verdict (design.md 3.10)
        const_cmd = f.share([GUARD(load(STORE(I(9, 16), line=34, fn_in="GAMMA_Cmd")), "eq", I(3))])
        f.run()
        for cid, why in ((same_fn, "computed from its own value at x.c:N"),
                         (other_fn, "computed from its own value at x.c:N"),
                         (const_here, "written at x.c:N in the function of the test")):
            a = f.act(cid)
            self.assertEqual((a["status"], a["guards"][0]["verdict"]), ("undecided", "undecided"), cid)
            self.assertEqual(a["guards"][0]["reason"], "written before the test: the location is " + why)
            self.assertEqual(len(a["other_writers"]), 1)
        a = f.act(const_cmd)
        self.assertEqual((a["status"], a["guards"][0]["lhs_values"]), ("on", [3]))
        self.assertEqual(a["other_writers"], [{"kind": "store", "site": {"file": "x.c", "line": 34}}])

    def test_store_of_a_cyclic_value(self):
        # `Count--` in another function, as the extractor records it when it meets the read again while it
        # describes the writers of that read: add(unknown "cyclic value", -1). The facts do not name the read
        # the cycle goes back to, so the store is not called a self-reference: it is counted, and the verdict
        # is not decided.
        f = Fix(rows=Copies.ROWS)
        f.g.store(1, "GAMMA_Init", sure=True, line=20)
        loc = dict(base="@GAMMA_Data", path=[F(5)])
        copy = STORE(f.mode(), line=20, fn_in="GAMMA_Init", sid=1)
        cyc = UNKNOWN("cyclic value")

        def load(*writers):
            return {"k": "load", "loc": loc, "bits": 16, "from": [INIT(I(0, 16)), copy] + list(writers)}
        dec = {"k": "binop", "op": "add", "lhs": cyc, "rhs": I(65535, 16), "bits": 16}
        counted = f.share([GUARD(load(STORE(dec, line=41, fn_in="GAMMA_Tick")), "eq", I(3))])
        # in one alternative of a value
        alt = f.share([GUARD(load(STORE(PHI(dec, I(3, 16)), line=42, fn_in="GAMMA_Tick")), "eq", I(3))])
        # `x = c ? x : 9` keeps the value or stores a constant: nothing is computed from the cycle
        keep = f.share([GUARD(load(STORE(PHI(cyc, I(9, 16)), line=43, fn_in="GAMMA_Cmd")), "eq", I(3))])
        # The cycle is inside the writers of what the store reads. `Tmp = x - 1; x = Tmp` and a copy of another
        # location that counts on its own (`x = Ticks`) give these same facts: the facts do not name the read a
        # cut goes back to. The second is not a countdown of x, but it cannot be told apart, so neither is decided.
        other = LOAD("@GAMMA_Data", F(6), bits=16, frm=[INIT(I(0, 16)), STORE(dec, line=45, fn_in="GAMMA_Tick")])
        copied = f.share([GUARD(load(STORE(other, line=44, fn_in="GAMMA_Cmd")), "eq", I(3))])
        # `Tmp = x; x = Tmp - 1`: the cut is the stored value of Tmp, below the subtraction
        tmp = LOAD("@GAMMA_Data", F(7), bits=16, frm=[INIT(I(0, 16)), STORE(cyc, line=46, fn_in="GAMMA_Tick")])
        via = {"k": "binop", "op": "sub", "lhs": tmp, "rhs": I(1, 16), "bits": 16}
        through = f.share([GUARD(load(STORE(via, line=47, fn_in="GAMMA_Tick")), "eq", I(3))])
        # `Tmp = x; x = Tmp`: the value goes round without arithmetic
        round_trip = f.share([GUARD(load(STORE(tmp, line=48, fn_in="GAMMA_Cmd")), "eq", I(3))])
        f.run()
        for cid, line in ((counted, 41), (alt, 42), (copied, 44), (through, 47)):
            a = f.act(cid)
            g = a["guards"][0]
            self.assertEqual((a["status"], g["verdict"]), ("undecided", "undecided"), cid)
            self.assertEqual(g["reason"], "written before the test: the location is written at x.c:N with a value "
                                          "computed from a cyclic value (a read that was being described; the "
                                          "facts do not name it)")
            self.assertEqual(g["counts"]["writes_computed_from_a_cyclic_value"], 1)
            self.assertEqual(a["other_writers"], [{"kind": "store", "site": {"file": "x.c", "line": line}}])
        for cid, line in ((keep, 43), (round_trip, 48)):
            a = f.act(cid)
            self.assertEqual((a["status"], a["guards"][0]["lhs_values"]), ("on", [3]), cid)
            self.assertNotIn("writes_computed_from_a_cyclic_value", a["guards"][0].get("counts") or {})
            self.assertEqual(a["other_writers"], [{"kind": "store", "site": {"file": "x.c", "line": line}}])
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)["activity"]
        self.assertEqual(run["events_by_counted_rule"]["writes_computed_from_a_cyclic_value"], 8)  # 4 calls x 2 keys
        self.assertEqual(sum(n for r, n in run["undecided_by_reason"].items() if "cyclic value" in r), 4)

    def test_constant_of_the_copying_function(self):
        # GAMMA_Init: `if (Rows[v].State == ENABLED) Local[v].Rate = Rows[v].Rate; else Local[v].Rate = 0;`
        # The constant is a source of the row, the copy is not a source of a disabled row.
        f = Fix(rows=self.ROWS)
        load = self.rate(f, self.V, guards=[self.state_guard(f)])
        f.g.store(8, "GAMMA_Init", guards=[f.g.stores[-1]["guards"][0], self.state_guard(f, DISABLED)], line=21)
        load["from"].append(STORE(I(0), line=21, dst=[F(7), XV(self.W, 2)], fn_in="GAMMA_Init", sid=8))
        cid = f.share([GUARD(load, "ne", I(0))], key=f.name(self.V))
        f.run()
        self.assertEqual(self.statuses(f, cid), ("on", "off"))
        g = f.act(cid, "BETA.Tbl")["guards"][0]
        self.assertEqual((g["lhs_values"], g["counts"]["constants_of_the_copying_function"]), ([0], 1))

    def test_writer_that_is_an_off_call(self):
        # an ID that only an API call writes, and that call is off: the ID keeps its initial zero
        f = Fix()
        get = f.g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("@GAMMA_Data", F(9)), 1: S("ALPHA.Tbl")},
                      guards=[GUARD(f.mode(), "eq", I(4))], id="gamma#get")
        ident = LOAD("@GAMMA_Data", F(9), bits=32, frm=[INIT(I(0)), OUT("gamma#get")])
        use = f.share([GUARD(ident, "ne", I(0))])
        on = f.g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("@GAMMA_Data", F(10)), 1: S("ALPHA.Tbl")},
                     guards=[GUARD(f.mode(), "eq", I(3))], id="gamma#get2")
        ident2 = LOAD("@GAMMA_Data", F(10), bits=32, frm=[INIT(I(0)), OUT("gamma#get2")])
        use2 = f.share([GUARD(ident2, "ne", I(0))])
        f.run()
        self.assertEqual((f.act(get)["status"], f.act(on)["status"]), ("off", "on"))
        a = f.act(use)
        self.assertEqual((a["status"], a["guards"][0]["verdict"], a["guards"][0]["lhs_values"]), ("off", "fails", [0]))
        self.assertIn("call gamma#get (CFE_TBL_Share) is off", a["basis"])
        self.assertEqual((a["other_writers"][0]["call"], a["other_writers"][0]["off"]), ("gamma#get", True))
        self.assertEqual(f.act(use2)["status"], "ungated")  # written by a call that is not off: run-time


class EmptyKeys(unittest.TestCase):
    """Rows whose key is the empty string name no resource: they give no event, and no key is made up for
    them. What was dropped stays visible on the events that remain."""
    V = "GAMMA_Main:iv1:0:1"

    def test_one_row_without_a_name(self):
        f = Fix(rows=(("ALPHA.Tbl", ENABLED, "", 5, 0), ("", DISABLED, "", 7, 0)), extra_zero_rows=2)
        plain = f.share([])
        rows = f.share([GUARD(f.row(1, 16, self.V), "eq", I(ENABLED), bits=32, lext="z")], key=f.name(self.V))
        f.run()
        e, = by_call(f.out["events"], plain)
        self.assertEqual((e["id"], e["resource"]["key"]), (plain, "ALPHA.Tbl"))
        self.assertEqual(e["resource"]["counts"]["zero_alternatives_dropped"], 1)
        # the row that has no name (it is not an unused row: its other members are set)
        self.assertEqual(e["resource"]["rows_without_key"], {"count": 1, "rows": ["default table image GAMMA.Cfg[1]"]})
        self.assertEqual(e["resource"]["counts"]["zero_rows_skipped"], 2)   # the unused rows are counted apart
        # with the rows matched: the event of the named row is on, and the row without a name is seen to be off
        e, = by_call(f.out["events"], rows)
        a = e["activity"]
        self.assertEqual((e["resource"]["key"], a["status"], a["correlation"]["rows"]), ("ALPHA.Tbl", "on", [0]))
        self.assertEqual(a["correlation"]["rows_without_key"], {"rows": [1], "rows_total": 1, "own_status": {"off": 1}})
        self.assertEqual({x["resource"]["key"] for x in f.out["events"] if x["call"] in (plain, rows)}, {"ALPHA.Tbl"})
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            self.assertEqual(json.load(fh)["activity"]["correlation"]["effects_with_rows_without_key"], 1)

    def test_every_row_without_a_name(self):
        f = Fix(rows=(("", ENABLED, "", 5, 0), ("", DISABLED, "", 7, 0)))
        cid = f.share([GUARD(f.row(2, 8), "ne", I(0, 8))])   # if (Rows[i].SemName[0])
        out = f.run()
        e, = by_call(out["events"], cid)
        r = e["resource"]
        self.assertEqual((r["key"], r["resolution"]), (None, "unknown"))
        self.assertEqual(r["why_unknown"], "empty key: every key alternative is the empty string or zero "
                                           "(dropped by drop_zero_alternatives): 1 distinct value(s) dropped, "
                                           "in 2 row(s)")
        self.assertEqual(r["reasons"][0]["category"], "empty key")
        self.assertEqual(r["counts"]["zero_alternatives_dropped"], 1)
        self.assertEqual(r["rows_without_key"]["count"], 2)
        self.assertEqual(e["activity"]["status"], "off")
        un = out["unresolved"]
        self.assertEqual(un["by_reason"]["empty key"], 1)
        self.assertEqual(un["by_reason"]["unsupported pattern"], 0)
        rel, = [x for x in out["relations"] if x["consumer"] == cid]
        self.assertEqual((rel["level"], rel["provider"], rel["why_unknown"]), ("unknown", None, r["why_unknown"]))
        # a key that has no value at all keeps the old label
        f = Fix()
        cid = f.g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("local:H"), 1: PHI()}, id="gamma#nokey")
        f.run()
        e, = by_call(f.out["events"], cid)
        self.assertEqual(e["resource"]["why_unknown"], "unsupported pattern: no key value")
        self.assertNotIn("rows_without_key", e["resource"])


    def test_zero_read_beside_another_unresolved_reason(self):
        """A key that is unresolved for another reason as well: the rows whose value was empty are not called
        rows without a key, and they leave no record in rows_without_key.jsonl."""
        import json, os
        for rows, key in (((("ALPHA.Tbl", ENABLED, "", 5, 0), ("", DISABLED, "", 7, 0)), "ALPHA.Tbl"),
                          ((("", ENABLED, "", 5, 0), ("", DISABLED, "", 7, 0)), None)):
            f = Fix(rows=rows)
            cid = f.g.api("GAMMA_Main", "CFE_TBL_Share", {0: ADDR("local:H"), 1: PHI(f.name(), UNKNOWN("value of a message"))},
                          id="gamma#mixed")
            clean = f.share([])
            out = f.run()
            e, = by_call(out["events"], cid)
            r = e["resource"]
            self.assertEqual(r["key"], key)
            self.assertNotIn("rows_without_key", r)
            self.assertEqual(r["zero_values_read"]["count"], len([x for x in rows if not x[0]]))
            self.assertEqual(r["zero_values_read"]["rows"][-1], "default table image GAMMA.Cfg[1]")
            if key is None:
                self.assertFalse(r["why_unknown"].startswith("empty key"), r["why_unknown"])
            else:
                self.assertTrue(r["unresolved_parts"])
            with open(os.path.join(out["paths"]["out"], "rows_without_key.jsonl")) as fh:
                recs = [json.loads(line) for line in fh]
            # only the call whose key has no other unresolved reason leaves a record
            self.assertEqual([x["call"] for x in recs], [clean])
            self.assertEqual("event_without_key" in recs[0], key is None)

    def test_zero_read_on_the_way_to_another_value_is_not_a_row_without_key(self):
        """Evaluator.normalize keeps the rows of the alternatives it drops, not every zero that was read."""
        from resdep.values import Vals, Alt, Evaluator

        class Ev:
            params = {"drop_zero_alternatives": True}
            stats = {"zero_alternatives_dropped": 0}
        raw = Vals()
        raw.add(Alt("", True, "default table image T"))
        raw.add(Alt("N", True, "default table image T"))
        raw.note_rows("", "default table image T", [(1,)])
        raw.note_rows("N", "default table image T", [(0,)])
        raw.empty_rows[("default table image T", (1,))] = True
        # a zero member of another table that was read while the value was resolved; 0 is not an alternative
        raw.note_rows(0, "default table image OTHER", [(0,), (1,)])
        raw.empty_rows[("default table image OTHER", (0,))] = True
        raw.empty_rows[("default table image OTHER", (1,))] = True
        v = Evaluator.normalize(Ev, raw, "{value}", "A")
        self.assertEqual(list(v.empty_rows), [("default table image T", (1,))])
        self.assertEqual([a.value for a in v.list()], ["N"])


class NotEvaluated(unittest.TestCase):
    def test_configuration_read_without_a_value(self):
        # the second byte of a name array: the read is one of the table image but gives no value
        f = Fix()
        byte1 = LOAD(f.tbl, F(2), X("*"), F(2), X(1), bits=8)
        only = f.share([GUARD(byte1, "eq", I(65, 8))])
        mixed = f.share([GUARD(f.mode(), "eq", I(3)), GUARD(byte1, "eq", I(65, 8))])
        f.run()
        a = f.act(only)
        self.assertEqual((a["status"], a["guards"][0]["verdict"]), ("undecided", "undecided"))
        self.assertTrue(a["guards"][0]["reason"].startswith("configuration value not read: "))
        a = f.act(mixed)
        self.assertEqual((a["status"], [g["verdict"] for g in a["guards"]]), ("undecided", ["holds", "undecided"]))

    def test_on_needs_every_guard_evaluated(self):
        f = Fix()
        addr = GUARD(ADDR("@GAMMA_Data", F(3)), "ne", I(0, 64))
        on = f.share([GUARD(f.mode(), "eq", I(3)), addr])
        off = f.share([GUARD(f.mode(), "eq", I(4)), addr])
        none = f.share([addr])
        f.run()
        a = f.act(on)
        self.assertEqual((a["status"], a["guards_not_evaluated"]), ("undecided", 1))
        self.assertEqual(a["status_reason"], "1 guard(s) of the call were not evaluated")
        self.assertEqual(f.act(off)["status"], "off")
        self.assertEqual((f.act(none)["status"], f.act(none)["guards_not_evaluated"]), ("ungated", 1))

    def test_some_needs_every_guard_evaluated(self):
        # `some` says that the guards hold for part of the rows; beside a guard that was not evaluated that is
        # not said either (design.md 3.10)
        f = Fix()
        addr = GUARD(ADDR("@GAMMA_Data", F(3)), "ne", I(0, 64))
        mixed = GUARD(f.row(1, 16), "eq", I(ENABLED))
        some = f.share([mixed])
        both = f.share([mixed, addr])
        f.run()
        self.assertEqual(f.act(some)["status"], "some")
        self.assertNotIn("status_reason", f.act(some))
        a = f.act(both)
        self.assertEqual((a["status"], a["guards_not_evaluated"], a["guards"][0]["verdict"]), ("undecided", 1, "some"))
        self.assertEqual(a["status_reason"], "1 guard(s) of the call were not evaluated")

    def test_rows_that_do_not_narrow_a_guard_are_not_proven(self):
        # the guard reads Local[k + 1] (no index variable on its own path), the store wrote Local[v + 1] from
        # Rows[v]: pinning k finds the key's row but does not tie the guarded value to it
        f = Fix()
        V = "GAMMA_Main:iv1:0:1"
        shifted = LOAD("@GAMMA_Data", F(7), X("*"), bits=16, frm=[
            INIT(I(0, 16)), STORE(LOAD(f.tbl, F(2), XV("GAMMA_Init:iv2:0:1"), F(1), bits=16), line=20)])
        other = LOAD(f.tbl, F(2), XV(V), F(4), bits=16)  # Flags: the same in every row
        cid = f.share([GUARD(shifted, "eq", I(ENABLED)), GUARD(other, "ne", I(0, 16), bits=16)], key=f.name(V))
        f.run()
        a = f.act(cid, "ALPHA.Tbl")
        self.assertEqual(a["status"], "some")
        self.assertEqual(a["correlation"], {"proven": False, "variables": [V],
                                            "reason": "the guarded value is not tied to the row of the key"})
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            corr = json.load(fh)["activity"]["correlation"]
        self.assertEqual(corr["alternatives_decided_by_rows"], 0)
        self.assertEqual(corr["effects_not_correlated_by_reason"],
                         {"the guarded value is not tied to the row of the key": 1})
        self.assertEqual(corr["events_not_correlated_by_reason"],
                         {"the guarded value is not tied to the row of the key": 2})
        # one call with the variable in common, one effect of it
        self.assertEqual((corr["calls_with_common_variable"], corr["effects_with_common_variable"]), (1, 1))


class Callers(unittest.TestCase):
    """Guards in the callers of the function that holds the API call."""

    def fix(self):
        f = Fix()
        f.g.fn("GAMMA_Send", linkage="internal").fn("GAMMA_Loop")
        f.g.call("GAMMA_Main", "GAMMA_Loop")
        return f

    def test_one_call_site_under_a_failing_guard(self):
        f = self.fix()
        f.g.call("GAMMA_Loop", "GAMMA_Send", guards=[GUARD(f.mode(), "eq", I(4), line=60)])
        cid = f.share([], caller="GAMMA_Send")
        f.run()
        a = f.act(cid)
        self.assertEqual((a["status"], a["guards"]), ("off", []))
        c = a["callers"]
        self.assertEqual((c["status"], c["own_status"], c["call_sites"]), ("off", "ungated", 1))
        self.assertEqual((c["guards"][0]["verdict"], c["guards"][0]["caller"], c["guards"][0]["site"]["line"]),
                         ("fails", "GAMMA_Loop", 60))
        self.assertEqual(a["basis"], "default table image GAMMA.Cfg")
        rel = [r for r in f.out["relations"] if r["consumer"].startswith(cid)]
        self.assertTrue(rel and all(r["activity"]["status"] == "off" for r in rel))

    def test_any_open_call_site_keeps_the_event(self):
        f = self.fix()
        f.g.call("GAMMA_Loop", "GAMMA_Send", guards=[GUARD(f.mode(), "eq", I(4))])
        f.g.call("GAMMA_Main", "GAMMA_Send")  # a second call site without a guard
        cid = f.share([], caller="GAMMA_Send")
        f.run()
        self.assertEqual(f.act(cid)["status"], "ungated")
        self.assertNotIn("callers", f.act(cid))
        # two sites, one off and one on: the call is reached through the one that is on
        f = self.fix()
        f.g.call("GAMMA_Loop", "GAMMA_Send", guards=[GUARD(f.mode(), "eq", I(4))])
        f.g.call("GAMMA_Main", "GAMMA_Send", guards=[GUARD(f.mode(), "eq", I(3))])
        cid = f.share([], caller="GAMMA_Send")
        f.run()
        self.assertEqual(f.act(cid)["status"], "on")

    def test_callers_two_levels_up_and_the_own_guards(self):
        f = self.fix()
        f.g.fn("GAMMA_Mid", linkage="internal")
        f.g.call("GAMMA_Loop", "GAMMA_Mid", guards=[GUARD(f.mode(), "eq", I(4))])
        f.g.call("GAMMA_Mid", "GAMMA_Send")
        cid = f.share([GUARD(f.mode(), "eq", I(3))], caller="GAMMA_Send")
        f.run()
        a = f.act(cid)
        self.assertEqual((a["status"], a["callers"]["own_status"]), ("off", "on"))
        f = self.fix()
        f.g.fn("GAMMA_Mid", linkage="internal")
        f.g.call("GAMMA_Loop", "GAMMA_Mid", guards=[GUARD(f.mode(), "eq", I(4))])
        f.g.call("GAMMA_Mid", "GAMMA_Send")
        cid = f.share([GUARD(f.mode(), "eq", I(3))], caller="GAMMA_Send")
        f.run(params={"caller_guard_depth": 1})
        self.assertEqual(f.act(cid)["status"], "on")
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)["activity"]["callers"]
        self.assertEqual(run["bound_hits"]["caller_guard_depth"], 1)

    def test_unknown_callers_say_nothing(self):
        # a function whose address is taken can be called from anywhere
        f = self.fix()
        f.g.call("GAMMA_Loop", "GAMMA_Send", guards=[GUARD(f.mode(), "eq", I(4))])
        f.g.call("GAMMA_Main", "Register", fn_args=[(0, "GAMMA_Send")])
        cid = f.share([], caller="GAMMA_Send")
        f.run()
        self.assertEqual(f.act(cid)["status"], "ungated")

    # ---- a guard that was not evaluated counts on the path it is on, in whichever function it stands

    def _layout(self, outer, inner, more=None):
        f = self.fix()
        known = lambda v: GUARD(f.mode(), "eq", I(v))
        unknown = GUARD(ADDR("@GAMMA_Data", F(3)), "ne", I(0, 64))  # an address compared: not evaluated
        pick = {"K": known(3), "X": known(4), "U": unknown}
        f.g.call("GAMMA_Loop", "GAMMA_Send", guards=[pick[c] for c in outer])
        if more is not None:
            f.g.call("GAMMA_Main", "GAMMA_Send", guards=[pick[c] for c in more])
        cid = f.share([pick[c] for c in inner], caller="GAMMA_Send")
        f.run()
        return f, cid

    def test_unevaluated_guard_on_either_side_of_the_call(self):
        for outer, inner, want in (("", "KU", "undecided"), ("U", "K", "undecided"), ("K", "U", "undecided"),
                                   ("U", "X", "off"), ("X", "U", "off"), ("U", "", "ungated"),
                                   ("KU", "", "undecided"), ("KU", "K", "undecided")):
            f, cid = self._layout(outer, inner)
            a = f.act(cid)
            self.assertEqual(a["status"], want, (outer, inner))
            self.assertNotIn("_status_before_unevaluated", a)
            if want == "undecided":
                self.assertIn("not evaluated", a["status_reason"], (outer, inner))
                rel = [r for r in f.out["relations"] if r["consumer"].startswith(cid)]
                self.assertTrue(rel and all(r["activity"]["status"] == "undecided" for r in rel), (outer, inner))
        f, cid = self._layout("U", "K")
        self.assertEqual(f.act(cid)["callers"]["guards_not_evaluated"], 1)

    def test_unevaluated_guard_on_one_of_two_paths(self):
        # reached through the path whose guards all hold: the other path does not take that away
        f, cid = self._layout("U", "K", more="K")
        self.assertEqual(f.act(cid)["status"], "on")
        f, cid = self._layout("KU", "", more="K")
        self.assertEqual(f.act(cid)["status"], "on")
        # both paths have a guard that was not evaluated
        f, cid = self._layout("U", "K", more="KU")
        self.assertEqual(f.act(cid)["status"], "undecided")
        # one path is off, the other has a guard that was not evaluated
        f, cid = self._layout("X", "K", more="U")
        self.assertEqual(f.act(cid)["status"], "undecided")
        # a path without any guard leaves the callee as it is
        f, cid = self._layout("U", "K", more="")
        self.assertEqual(f.act(cid)["status"], "on")
        self.assertNotIn("callers", f.act(cid))
        # ... and the event records what the other paths carry
        self.assertEqual(f.act(cid)["caller_paths"], {"paths": 2, "without_guards": 1,
                                                      "with_guards_not_evaluated": 1, "with_configuration_guards": 0})
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)["activity"]["callers"]
        self.assertEqual((run["effects_with_unevaluated_guard_on_some_caller_path"],
                          run["events_with_unevaluated_guard_on_some_caller_path"]), (1, 2))
        f, cid = self._layout("X", "", more="")
        self.assertEqual(f.act(cid)["caller_paths"], {"paths": 2, "without_guards": 1,
                                                      "with_guards_not_evaluated": 0, "with_configuration_guards": 1})
        f, cid = self._layout("", "", more="")
        self.assertNotIn("caller_paths", f.act(cid))

    def test_holding_path_beside_a_path_with_only_unevaluated_guards(self):
        """GAMMA_Send has two call sites: one under a configuration guard that holds, one under a guard that was
        not evaluated; the call itself has no guard. The path that holds gives the status, as it does when the
        other path has a holding guard too (K | KU)."""
        import json, os
        from resdep.report import run_report
        for outer, more in (("K", "U"), ("K", "KU"), ("U", "K")):
            f, cid = self._layout(outer, "", more=more)
            a = f.act(cid)
            self.assertEqual(a["status"], "on", (outer, more))
            self.assertNotIn("status_reason", a)
            self.assertNotIn("guards_not_evaluated", a["callers"])
            self.assertEqual(a["caller_paths"], {"paths": 2, "without_guards": 0, "with_guards_not_evaluated": 1,
                                                 "with_configuration_guards": 2 if "KU" in (outer, more) else 1})
            rel = [r for r in f.out["relations"] if r["consumer"].startswith(cid)]
            self.assertTrue(rel)
            for r in rel:
                self.assertEqual((r["activity"]["status"], r["activity"]["consumer"]), ("on", "on"))
                self.assertNotIn("status_reason", r["activity"])
        # one path is off and the other has only a guard that was not evaluated: nothing is known of the second
        # path, the event stays ungated with the count, and the table puts it under "some caller path"
        f, cid = self._layout("X", "", more="U")
        a = f.act(cid)
        self.assertEqual((a["status"], a["callers"]["guards_not_evaluated"]), ("ungated", 1))
        self.assertEqual(a["caller_paths"]["with_guards_not_evaluated"], 1)
        run_report(f.out["paths"]["out"])
        with open(os.path.join(f.out["paths"]["out"], "report.json")) as fh:
            classes = json.load(fh)["activity"]["ungated_events_by_unevaluated_guards"]
        self.assertEqual([c for c in classes if c["callers"].startswith(("every", "some"))],
                         [{"own_guards_not_evaluated": "no", "events": 2,
                           "callers": "some caller path has a guard that was not evaluated"}])
        # both paths have only a guard that was not evaluated: every path
        f, cid = self._layout("U", "", more="U")
        self.assertEqual((f.act(cid)["status"], f.act(cid)["callers"]["guards_not_evaluated"]), ("ungated", 1))
        self.assertNotIn("caller_paths", f.act(cid))
        run_report(f.out["paths"]["out"])
        with open(os.path.join(f.out["paths"]["out"], "report.json")) as fh:
            classes = json.load(fh)["activity"]["ungated_events_by_unevaluated_guards"]
        self.assertEqual([c["callers"] for c in classes if c["callers"].startswith(("every", "some"))],
                         ["every caller path has a guard that was not evaluated"])

    def test_counters_of_unknown_callers_by_unit(self):
        # three entry functions hold API calls: GAMMA_Main (register with two effects, get address, a share with
        # two key alternatives), ALPHA_Main and BETA_Main (a register with two effects each)
        f = self.fix()
        f.g.call("GAMMA_Loop", "GAMMA_Send")
        inner = f.share([], caller="GAMMA_Send")      # all callers known: not in these numbers
        outer = f.share([])
        f.run()
        import json, os
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)["activity"]["callers"]
        # an entry function has no callers to look at: it is not counted as "callers not known"
        self.assertEqual((run["functions_that_are_entry_functions"], run["effects_in_entry_functions"],
                          run["events_in_entry_functions"]), (3, 8, 9))
        for unit in ("functions", "effects", "events"):
            self.assertEqual(run[unit + "_without_known_callers_by_reason"], {})
        marked = [e for e in f.out["events"] if e["activity"].get("entry_function")]
        self.assertEqual(len(marked), 9)
        self.assertEqual(len({(e["module"], e["function"]) for e in marked}), 3)
        self.assertEqual(len({(e["call"], e["effect"], e["actor"]) for e in marked}), 8)
        self.assertFalse([e for e in f.out["events"] if e["activity"].get("callers_unknown")])
        self.assertTrue(f.act(outer)["entry_function"])
        self.assertNotIn("entry_function", f.act(inner))
        self.assertNotIn("callers_unknown", f.act(inner))
        # a function that is called through a pointer is one whose callers are not all known
        f = self.fix()
        f.g.call("GAMMA_Loop", "GAMMA_Send")
        f.g.call("GAMMA_Main", "Register", fn_args=[(0, "GAMMA_Send")])
        inner = f.share([], caller="GAMMA_Send")
        f.run()
        with open(os.path.join(f.out["paths"]["out"], "run.json")) as fh:
            run = json.load(fh)["activity"]["callers"]
        why = "the function is called through a pointer"
        self.assertEqual(run["functions_without_known_callers_by_reason"], {why: 1})
        self.assertEqual(run["events_without_known_callers_by_reason"], {why: 2})
        self.assertEqual(f.act(inner)["callers_unknown"], why)

    def test_unevaluated_guard_two_levels_up(self):
        f = self.fix()
        f.g.fn("GAMMA_Mid", linkage="internal")
        f.g.call("GAMMA_Loop", "GAMMA_Mid", guards=[GUARD(ADDR("@GAMMA_Data", F(3)), "ne", I(0, 64))])
        f.g.call("GAMMA_Mid", "GAMMA_Send", guards=[GUARD(f.mode(), "eq", I(3))])
        cid = f.share([], caller="GAMMA_Send")
        f.run()
        a = f.act(cid)
        self.assertEqual((a["status"], a["callers"]["own_status"]), ("undecided", "ungated"))


if __name__ == "__main__":
    unittest.main()
