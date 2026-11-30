from pathlib import Path
from unittest.mock import Mock

import pytest

from text_to_sql_agent.app.agent.graph.graph_visualizer import GraphVisualizer


def test_generate_loads_package_template_outside_project_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.chdir(tmp_path)
    graph = Mock()
    graph.get_graph.return_value.draw_mermaid.return_value = (
        "flowchart TD\n  A --> B"
    )
    visualizer = GraphVisualizer(output_dir=tmp_path / "graphs")

    result = visualizer.generate(graph, "sales")

    html_path = tmp_path / "graphs" / "sales.html"
    assert result["html_path"] == str(html_path)
    html = html_path.read_text(encoding="utf-8")
    assert "<title>sales - LangGraph Visualization</title>" in html
    assert "A --&gt; B" in html
