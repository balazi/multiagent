CREATE TABLE loans (
  id INT AUTO_INCREMENT PRIMARY KEY,
  customer_id INT NOT NULL,
  loan_type VARCHAR(255) NOT NULL,
  origination_date DATE NOT NULL,
  amount DECIMAL(10, 2) NOT NULL,
  outstanding_balance DECIMAL(10, 2) NOT NULL,
  terms INT NOT NULL,
  monthly_payment DECIMAL(10, 2) NOT NULL,
  next_payment_date DATE NOT NULL
);

INSERT INTO loans (customer_id, loan_type, origination_date, amount, outstanding_balance, terms, monthly_payment, next_payment_date) VALUES
(1, 'auto', '2023-01-15', 25000.00, 12024.04, 60, 471.78, '2025-10-01'),
(1, 'personal', '2024-05-20', 15000.00, 10159.25, 48, 359.19, '2025-10-15');

CREATE TABLE IF NOT EXISTS loan_applications (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  customer_id INT NOT NULL,
  loan_type VARCHAR(64) NOT NULL,
  requested_amount_usd DECIMAL(12, 2) NULL,
  purpose VARCHAR(512) NOT NULL,
  existing_outstanding_balance_usd DECIMAL(12, 2) NOT NULL,
  minimum_required_equity_usd DECIMAL(12, 2) NULL,
  meets_minimum_equity BOOLEAN NULL,
  customer_rating VARCHAR(16) NULL,
  decision ENUM('approved', 'rejected', 'referred') NOT NULL,
  decision_reason_code VARCHAR(128) NOT NULL,
  manager_review_status ENUM('pending', 'approved', 'rejected') NOT NULL DEFAULT 'pending',
  manager_review_notes TEXT NULL,
  manager_reviewed_by VARCHAR(255) NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  manager_reviewed_at TIMESTAMP NULL DEFAULT NULL
);
