const { buildModule } = require("@nomicfoundation/hardhat-ignition/modules");

module.exports = buildModule("AuditRegistryModule", (m) => {
  const auditRegistry = m.contract("AuditRegistry");
  return { auditRegistry };
});
