# Product language

Navigation and section names are owned by the product and stay identical across workspaces. Workspaces may enable or disable capabilities, but must not rename sections. Keep the UI vocabulary in `ui/src/product.ts` aligned with the backend capability catalog in `backend/services/workspaces/settings.py`.

Research sections: Overview, Research, Directory, Portfolio, Theses, Trends, Monitoring, Reports, Drafts, Research tasks.

Console destinations: System health, Usage & costs, Sources & integrations, Automations, Activity, Research configuration, Knowledge library, Coverage management, Quality & evaluation, Members & access.

Directory is generic. Companies, stocks, funds, people, labs, and other configured types are records and filters inside Directory, not alternative navigation names. Workspace names, record names, research focuses, and type names remain workspace data. Specialized research panels must be explicitly configured; do not infer AI-lab behavior from a section name or impose AI-specific defaults on new workspaces.

Legacy capability IDs and URLs (such as `labs`, `book`, `radar`, `/intel/labs`) are compatibility identifiers, not display names. Preserve saved links and data identities when changing presentation.

Lead research views with developments, relevance, evidence, and useful next actions. Keep operational traces and advanced configuration behind explicit details or in the console. Separate priority from evidence status and predictive confidence. Label known sample data and incomplete coverage accurately.
