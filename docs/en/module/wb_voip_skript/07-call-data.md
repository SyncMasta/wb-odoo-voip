---
id: "call-data"
slug: "/wb-voip-skript/call-data"
title: "Call data on the opportunity and the contact"
sidebar_label: "Call data"
sidebar_position: 7
---

# Call data on the opportunity and the contact

Every answer appears in the **Call data** tab of the opportunity and the contact with the columns **Recorded on**,
**Question text**, **Answer**, **Special category** and **Agent**, optionally **Written to field** and **Field note**.
Answers cannot be edited or deleted there.

- Normal answers can be read by everyone who may read the opportunity (without one: the contact).
- Answers of special categories can be read only by the salesperson of the opportunity, script editors and the
  recording agent while the run is open.

Possible entries in **Field note**:

| Note | Meaning |
|---|---|
| No opportunity to write the field to. | The run has no opportunity. |
| No contact to write the field to. | The run has no contact. |
| The field cannot be used. | The field is not (or no longer) allowed. |
| You are not allowed to change this record. | The agent lacks write access. |
| The value does not fit the field. | The field rejected the value. |
| Only whole numbers fit this field. | Decimal number for an integer field. |
| The text is too long for this field. | Text longer than the field allows. |
| The value is not an option of this field. | The option matches no value of the selection field. |
| The value does not match exactly one entry. | Country or state not found unambiguously. |
