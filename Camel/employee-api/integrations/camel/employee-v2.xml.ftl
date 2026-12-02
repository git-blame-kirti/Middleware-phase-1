<#ftl output_format="XML" auto_esc=true>
<EmployeeRecord>
  <EmployeeId>${body.id?c}</EmployeeId>
  <FullName>${body.full_name}</FullName>
  <Email>${body.email}</Email>
  <Department>${body.department_name}</Department>
  <Designation>${body.designation}</Designation>
  <Status>${body.status}</Status>
  <EmployeeCode>EMP-${body.id?c}</EmployeeCode>
</EmployeeRecord>
