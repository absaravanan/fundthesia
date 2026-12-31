"""Agreed workflow measurement protocols, corrections and frozen results."""
from alembic import op

revision = '0057_workflow_measurements'
down_revision = '0056_expectation_ranges'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("\nCREATE TABLE workflow_measurement_protocols (\n\tid VARCHAR NOT NULL, \n\tfund_id VARCHAR NOT NULL, \n\tevaluator_id VARCHAR NOT NULL, \n\tsettings JSONB NOT NULL, \n\tprotocol_hash VARCHAR NOT NULL, \n\trecorded_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tidempotency_key VARCHAR NOT NULL, \n\trequest_hash VARCHAR NOT NULL, \n\tvisibility VARCHAR NOT NULL, \n\towner_id VARCHAR, \n\tworkspace_id VARCHAR NOT NULL, \n\tPRIMARY KEY (id, workspace_id), \n\tFOREIGN KEY(workspace_id, fund_id) REFERENCES kg_nodes (workspace_id, id), \n\tUNIQUE (workspace_id, owner_id, idempotency_key), \n\tCONSTRAINT workflow_measurement_protocol_visibility CHECK (visibility in ('private', 'workspace') and owner_id is not null), \n\tFOREIGN KEY(workspace_id) REFERENCES workspaces (id)\n)\n\n")
    op.execute('CREATE INDEX ix_workflow_measurement_protocols_owner_id ON workflow_measurement_protocols (owner_id)')
    op.execute('CREATE INDEX ix_workflow_measurement_protocols_workspace_id ON workflow_measurement_protocols (workspace_id)')
    op.execute('\nCREATE TABLE workflow_measurement_agreements (\n\tid VARCHAR NOT NULL, \n\tprotocol_id VARCHAR NOT NULL, \n\tevaluator_id VARCHAR NOT NULL, \n\tstatement VARCHAR NOT NULL, \n\tcontent_hash VARCHAR NOT NULL, \n\trecorded_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tvisibility VARCHAR NOT NULL, \n\towner_id VARCHAR, \n\tworkspace_id VARCHAR NOT NULL, \n\tPRIMARY KEY (id, workspace_id), \n\tFOREIGN KEY(workspace_id, protocol_id) REFERENCES workflow_measurement_protocols (workspace_id, id), \n\tUNIQUE (workspace_id, protocol_id), \n\tFOREIGN KEY(workspace_id) REFERENCES workspaces (id)\n)\n\n')
    op.execute('CREATE INDEX ix_workflow_measurement_agreements_owner_id ON workflow_measurement_agreements (owner_id)')
    op.execute('CREATE INDEX ix_workflow_measurement_agreements_workspace_id ON workflow_measurement_agreements (workspace_id)')
    op.execute('\nCREATE TABLE workflow_measurement_observations (\n\tid VARCHAR NOT NULL, \n\tprotocol_id VARCHAR NOT NULL, \n\tsubject_key VARCHAR NOT NULL, \n\tprevious_id VARCHAR, \n\tevaluator_id VARCHAR NOT NULL, \n\tpayload JSONB NOT NULL, \n\tcontent_hash VARCHAR NOT NULL, \n\trecorded_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tidempotency_key VARCHAR NOT NULL, \n\trequest_hash VARCHAR NOT NULL, \n\tvisibility VARCHAR NOT NULL, \n\towner_id VARCHAR, \n\tworkspace_id VARCHAR NOT NULL, \n\tPRIMARY KEY (id, workspace_id), \n\tFOREIGN KEY(workspace_id, protocol_id) REFERENCES workflow_measurement_protocols (workspace_id, id), \n\tFOREIGN KEY(workspace_id, previous_id) REFERENCES workflow_measurement_observations (workspace_id, id), \n\tUNIQUE (workspace_id, owner_id, idempotency_key), \n\tUNIQUE (workspace_id, previous_id), \n\tFOREIGN KEY(workspace_id) REFERENCES workspaces (id)\n)\n\n')
    op.execute('CREATE INDEX ix_workflow_measurement_observations_owner_id ON workflow_measurement_observations (owner_id)')
    op.execute('CREATE INDEX ix_workflow_measurement_observations_workspace_id ON workflow_measurement_observations (workspace_id)')
    op.execute('CREATE UNIQUE INDEX uq_workflow_measurement_root ON workflow_measurement_observations (workspace_id, protocol_id, subject_key) WHERE previous_id IS NULL')
    op.execute('\nCREATE TABLE workflow_measurement_results (\n\tid VARCHAR NOT NULL, \n\tprotocol_id VARCHAR NOT NULL, \n\teval_run_id VARCHAR NOT NULL, \n\tinputs JSONB NOT NULL, \n\tcontent_hash VARCHAR NOT NULL, \n\trecorded_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tvisibility VARCHAR NOT NULL, \n\towner_id VARCHAR, \n\tworkspace_id VARCHAR NOT NULL, \n\tPRIMARY KEY (id, workspace_id), \n\tFOREIGN KEY(workspace_id, protocol_id) REFERENCES workflow_measurement_protocols (workspace_id, id), \n\tFOREIGN KEY(workspace_id, eval_run_id) REFERENCES eval_runs (workspace_id, id), \n\tUNIQUE (workspace_id, protocol_id), \n\tUNIQUE (workspace_id, eval_run_id), \n\tFOREIGN KEY(workspace_id) REFERENCES workspaces (id)\n)\n\n')
    op.execute('CREATE INDEX ix_workflow_measurement_results_owner_id ON workflow_measurement_results (owner_id)')
    op.execute('CREATE INDEX ix_workflow_measurement_results_workspace_id ON workflow_measurement_results (workspace_id)')


def downgrade():
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM workflow_measurement_protocols) THEN RAISE EXCEPTION 'Cannot discard retained workflow measurement studies'; END IF; END $$")
    op.drop_table('workflow_measurement_results')
    op.drop_table('workflow_measurement_observations')
    op.drop_table('workflow_measurement_agreements')
    op.drop_table('workflow_measurement_protocols')
