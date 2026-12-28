"""Load the CZ roster and source documents without posting historical expenses twice."""
import json
from datetime import datetime
from pathlib import Path

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ROOT = Path(__file__).parent


def rows(name):
    return json.loads((ROOT / (name + '.json')).read_text())


def seed(company, create):
    create_custom_fields({
        'Employee': [
            {'fieldname': 'custom_cz_roles', 'label': '历史岗位角色', 'fieldtype': 'Small Text',
             'read_only': 1, 'insert_after': 'designation'},
        ],
        'Customer': [
            {'fieldname': 'custom_cz_merchant', 'label': '历史商户编号', 'fieldtype': 'Data',
             'read_only': 1, 'insert_after': 'customer_name'},
            {'fieldname': 'custom_cz_city', 'label': '经营城市', 'fieldtype': 'Data',
             'read_only': 1, 'insert_after': 'custom_cz_merchant'},
            {'fieldname': 'custom_cz_category', 'label': '经营品类', 'fieldtype': 'Data',
             'read_only': 1, 'insert_after': 'custom_cz_city'},
        ],
        'Expense Claim': [
            {'fieldname': 'custom_cz_approver', 'label': '历史审批人', 'fieldtype': 'Link',
             'options': 'Employee', 'read_only': 1, 'insert_after': 'approval_status'},
            {'fieldname': 'custom_cz_shop', 'label': '关联商户', 'fieldtype': 'Link',
             'options': 'Customer', 'read_only': 1, 'insert_after': 'custom_cz_approver'},
            {'fieldname': 'custom_cz_recorded_at', 'label': '原始记录时间', 'fieldtype': 'Data',
             'read_only': 1, 'insert_after': 'custom_cz_shop'},
        ],
    })
    departments = {name: create('Department', {'department_name': name, 'company': company},
                                {'department_name': name, 'company': company}).name
                   for name in rows('departments')}
    people = rows('employees')
    for p in people:
        create('Designation', {'designation_name': p['designation']}, p['designation'])
        create('Employee', {
            'employee_number': p['id'], 'first_name': p['firstName'], 'last_name': p['lastName'],
            'company_email': p['email'], 'gender': p['gender'], 'date_of_birth': p['dateOfBirth'],
            'date_of_joining': p['dateOfJoining'], 'department': departments[p['department']],
            'company': company, 'designation': p['designation'], 'status': 'Active',
            'custom_cz_roles': ', '.join(p['roles']),
        }, p['id'])
    for p in people:
        if p['reportsTo']:
            frappe.db.set_value('Employee', p['id'], 'reports_to', p['reportsTo'])
    customers = {}
    for m in rows('merchants'):
        customer = create('Customer', {'customer_name': m['name'], 'custom_cz_merchant': m['id'],
                          'custom_cz_city': m['city'], 'custom_cz_category': m['category'],
                          'customer_type': 'Company', 'customer_group': 'Commercial',
                          'territory': 'Rest Of The World'}, {'custom_cz_merchant': m['id']})
        customers[m['id']] = customer.name
    for r in rows('expenses'):
        if frappe.db.exists('Expense Claim', r['key']):
            continue
        day = datetime.fromisoformat(r['at']).date()
        claim = frappe.get_doc({'doctype': 'Expense Claim', 'company': company, 'employee': r['author'],
            'posting_date': day, 'approval_status': 'Approved' if r['approved'] else 'Draft',
            'custom_cz_approver': r['approver'], 'custom_cz_shop': customers[r['shop']],
            'custom_cz_recorded_at': r['at'], 'remark': r['detail'],
            'expenses': [{'expense_date': day, 'expense_type': 'Travel', 'description': r['detail'],
                          'amount': r['amount'], 'sanctioned_amount': r['amount'] if r['approved'] else 0}]})
        # Inserting preserves the recorded approval; submitting would create a new GL posting.
        claim.insert(ignore_permissions=True, set_name=r['key'])
