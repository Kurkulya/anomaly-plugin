ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoices FORCE ROW LEVEL SECURITY;

CREATE POLICY invoices_by_account ON invoices
    USING (account_id = current_setting('app.account_id')::integer);

CREATE ROLE app_reports LOGIN;
ALTER ROLE app_reports BYPASSRLS;
GRANT SELECT ON invoices TO app_reports;
