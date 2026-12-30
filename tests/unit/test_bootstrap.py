from illapa_agent.bootstrap import registered_modules


def test_solo_se_registran_modulos_con_datos_reales() -> None:
    assert [m.name for m in registered_modules()] == ["editorial"]
