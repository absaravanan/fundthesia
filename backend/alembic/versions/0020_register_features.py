"""Scope register, graph, market panels and signal stores by workspace.

All legacy rows stay in Frontier. Existing natural keys become workspace-local;
foreign references between register rows include that same workspace.
"""
import sqlalchemy as sa

from alembic import op

revision = "0020_register_features"
down_revision = "0019_publication_revisions"
branch_labels = depends_on = None

TABLES = (
    "kg_nodes", "kg_edges", "register_membership", "affiliations", "identities", "channels", "claims",
    "register_changelog", "resolution_judgements", "register_candidates", "contributor_scores", "resolution_queue",
    "coverage_gaps", "outbox", "push_deliveries", "websub_subscriptions", "item_embeddings", "features",
    "price_bars", "fundamentals", "lab_kpis", "lab_compute_contracts", "model_benchmarks", "read_cursors",
    "experiment_cards", "holdings_13f",
)
# The pre-migration constraints are fixed; do not import application metadata.
REFERENCES = {
    "kg_edges": [("src", "fk_edge_src_workspace"), ("dst", "fk_edge_dst_workspace")],
    "register_membership": [("node_id", "fk_registermembership_node_id_workspace")],
    "affiliations": [("person_id", "fk_affiliation_person_id_workspace"), ("org_id", "fk_affiliation_org_id_workspace")],
    "identities": [("node_id", "fk_identity_node_id_workspace")],
    "channels": [("node_id", "fk_channel_node_id_workspace")],
    "claims": [("entity_id", "fk_claim_entity_id_workspace")],
}
RENAMED = {
    "register_changelog_seq_key": "uq_register_changelog_seq",
    "experiment_cards_insight_id_key": "uq_experiment_insight",
}


def _constraints():
    inspector = sa.inspect(op.get_bind())
    return {t: {"pk": inspector.get_pk_constraint(t), "unique": inspector.get_unique_constraints(t),
                "fks": inspector.get_foreign_keys(t)} for t in TABLES}


def upgrade():
    before = _constraints()
    for table in TABLES:
        op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    # Drop referencing constraints before changing their parent primary key.
    for table, state in before.items():
        for fk in state["fks"]:
            if fk["referred_table"] in TABLES:
                op.drop_constraint(fk["name"], table, type_="foreignkey")
    for table, state in before.items():
        pk = state["pk"]
        op.drop_constraint(pk["name"], table, type_="primary")
        op.create_primary_key(pk["name"], table, [*pk["constrained_columns"], "workspace_id"])
        for uq in state["unique"]:
            op.drop_constraint(uq["name"], table, type_="unique")
            op.create_unique_constraint(RENAMED.get(uq["name"], uq["name"]), table, ["workspace_id", *uq["column_names"]])
    for table, refs in REFERENCES.items():
        for column, name in refs:
            op.create_foreign_key(name, table, "kg_nodes", ["workspace_id", column], ["workspace_id", "id"])
    for table in TABLES:
        op.alter_column(table, "workspace_id", server_default=None)


def downgrade():
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f'SELECT 1 FROM "{table}" WHERE workspace_id <> :legacy LIMIT 1'), {"legacy": "frontier"}).first():
            raise RuntimeError("Cannot discard register/feature workspace ownership while non-Frontier data exists")
    before = _constraints()
    for table, refs in REFERENCES.items():
        for _, name in refs:
            op.drop_constraint(name, table, type_="foreignkey")
    inverse = {v: k for k, v in RENAMED.items()}
    for table, state in before.items():
        pk = state["pk"]
        op.drop_constraint(pk["name"], table, type_="primary")
        op.create_primary_key(pk["name"], table, [c for c in pk["constrained_columns"] if c != "workspace_id"])
        for uq in state["unique"]:
            op.drop_constraint(uq["name"], table, type_="unique")
            op.create_unique_constraint(inverse.get(uq["name"], uq["name"]), table, [c for c in uq["column_names"] if c != "workspace_id"])
    for table, refs in REFERENCES.items():
        for column, _ in refs:
            op.create_foreign_key(f"{table}_{column}_fkey", table, "kg_nodes", [column], ["id"])
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
