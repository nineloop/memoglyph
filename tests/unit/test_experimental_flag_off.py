"""Import différé du générateur de compte rendu."""
def test_report_n_importe_pas_l_experimental_au_chargement():
    """Le routage structuré charge son générateur à la demande."""
    import ast

    import core.report as report

    tree = ast.parse(open(report.__file__, encoding="utf-8").read())
    top_level_imports: list[str] = []
    for node in tree.body:  # UNIQUEMENT le niveau module (pas les corps de fonction)
        if isinstance(node, ast.Import):
            top_level_imports += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            top_level_imports.append(node.module or "")
    assert not any("experimental" in m for m in top_level_imports), (
        f"import expérimental au niveau module : {top_level_imports}"
    )
