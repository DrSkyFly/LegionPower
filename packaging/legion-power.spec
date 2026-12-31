Name:           legion-power
Version:        0.8.0
Release:        1
Summary:        Lenovo Legion power profile and Custom limit controller
License:        GPL-2.0-only
Packager:       Legion Power
URL:            https://github.com/DrSkyFly/LegionPower
BuildArch:      noarch
Source0:        %{name}-%{version}.tar.xz
Requires:       python3 >= 3.10, python3-gobject, gtk4 >= 4.14, libadwaita >= 1.5, polkit, kmod

%description
GTK and command-line controls for the Lenovo GameZone and Other Mode
interfaces provided by the running kernel. Does not include a kernel module.

%prep
%setup -q

%install
mkdir -p "%{buildroot}"
./packaging/stage-app "%{buildroot}"

%files
%{_bindir}/legion-power
%{_prefix}/lib/legion-power
%{_datadir}/applications/local.legionpower.LegionPower.desktop
%{_datadir}/icons/hicolor/scalable/apps/local.legionpower.LegionPower.svg
%{_datadir}/polkit-1/actions/local.legionpower.policy
%license %{_datadir}/licenses/legion-power/LICENSE
