# -*- coding: utf-8 -*-


def post_init_hook(env):
    """Turn the cut plan on for the Gabion1 companies when the module installs.

    Corten companies are left off, so the tools never appear there. The flag is
    a per-company setting (Settings > Gabion Cut) and can be changed later.
    """
    companies = env["res.company"].search([("name", "=like", "Gabion%")])
    if companies:
        companies.write({"gabion_cut_enabled": True})
