
from pathlib import Path
from datetime import datetime, timezone
import re
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape


class GraphVisualizer:
    def __init__(
        self,
        output_dir: str | Path = "artifacts/graphs",
        template_dir: str | Path | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        if template_dir is None:
            template_dir = Path(__file__).resolve().parents[2] / "templates"

        self.template_env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=select_autoescape(
                enabled_extensions=("html", "htm", "xml")
            )
        )

    def generate(
        self,
        graph: Any,
        graph_name: str,
        include_subgraphs: bool = True,
    ) -> dict[str, str]:

        safe_name = re.sub(
            r"[^a-zA-Z0-9_-]", "_", graph_name
        )

        # Extract graph structure
        graph_view = graph.get_graph(
            xray=include_subgraphs
        )

        # Generate Mermaid definition
        mermaid_content = graph_view.draw_mermaid()

        # Load HTML template
        template = self.template_env.get_template(
            "graph_visualization.html"
        )

        generated_at = datetime.now(
            timezone.utc
        ).isoformat()

        # Render HTML
        html_content = template.render(
            graph_name=safe_name,
            mermaid_content=mermaid_content,
            generated_at=generated_at,
        )

        # Save HTML file
        html_path = self.output_dir / f"{safe_name}.html"

        html_path.write_text(
            html_content,
            encoding="utf-8"
        )

        return {
            "graph_name": safe_name,
            "html_path": str(html_path),
            "generated_at": generated_at,
        }
