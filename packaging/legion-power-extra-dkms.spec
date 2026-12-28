Name:           legion-power-extra-dkms
Version:        0.5.0
Release:        1
Summary:        Lenovo Legion Gen 8-10 WMI power and thermal controls (DKMS)
License:        GPL-2.0-only
Packager:       Legion Power
URL:            https://github.com/DrSkyFly/LegionPower
BuildArch:      noarch
Source0:        %{name}-%{version}.tar.xz
Requires:       dkms >= 3.0, kmod
Requires(posttrans): dkms
Requires(preun): dkms

%description
Optional DKMS sources for the Lenovo Legion WMI companion driver.
Install kernel-devel matching the target kernel. The driver discovers
supported settings from firmware and is loaded only on request.

%prep
%setup -q

%install
mkdir -p "%{buildroot}"
./packaging/stage-driver "%{buildroot}"

# Register after removal of the preceding version during a package upgrade.
%posttrans
/usr/lib/dkms/common.postinst legion-power-extra %{version} /usr/share/legion-power "" ""

%preun
if [ -d /var/lib/dkms/legion-power-extra/%{version} ]; then
    /usr/bin/dkms remove -m legion-power-extra -v %{version} --all
fi

%files
%{_prefix}/src/legion-power-extra-%{version}
%{_datadir}/legion-power/extra-dkms
%license %{_datadir}/licenses/legion-power-extra-dkms/LICENSE
