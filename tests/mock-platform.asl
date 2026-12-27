DefinitionBlock ("", "SSDT", 2, "TEST", "MOCKS", 0x1)
{
    External (\MCSK, FieldUnitObj)
    External (\GTYP, FieldUnitObj)
    External (\CPTY, FieldUnitObj)
    External (\_SB.PCI0.LPC0.EC0.ACMO, FieldUnitObj)
    External (\_SB.PCI0.LPC0.EC0.ADPT, FieldUnitObj)
    External (\_SB.PCI0.LPC0.EC0.FANS, FieldUnitObj)
    External (\_SB.PCI0.LPC0.EC0.FA2S, FieldUnitObj)
    External (\_SB.PCI0.GPP0, DeviceObj)
    Scope (\_SB) {
        Device (NPCF) {Name (_HID, "TST0001")}
        Method (ALIB, 2, NotSerialized) { Return (Zero) }
    }
    Scope (\_SB.PCI0.GPP0) {
        Device (PEGP) {Name (_ADR, Zero)}
    }
    Method (TST0, 0, NotSerialized)
    {
        Store (One, \MCSK)
        Store (0x02, \GTYP)
        Store (0x09, \CPTY)
        Store (One, \_SB.PCI0.LPC0.EC0.ACMO)
        Store (One, \_SB.PCI0.LPC0.EC0.ADPT)
        Store (0x19, \_SB.PCI0.LPC0.EC0.FANS)
        Store (0x23, \_SB.PCI0.LPC0.EC0.FA2S)
        Return (One)
    }
}
