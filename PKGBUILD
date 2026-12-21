# Maintainer: Luk
pkgname=wfctl
pkgver=0.2.1
pkgrel=1
pkgdesc="Display-, Pumpen- und GIF-Steuerung für die GIGABYTE AORUS WATERFORCE X 360"
arch=('any')
license=('MIT')
depends=('python' 'ffmpeg' 'pyside6')
makedepends=('python-build' 'python-installer' 'python-setuptools' 'python-wheel')
optdepends=('lm_sensors: Pumpe und Kühlmittel auch per "sensors" anzeigen')
install=wfctl.install

build() {
  cd "$startdir"
  rm -rf dist build
  python -m build --wheel --no-isolation
}

check() {
  cd "$startdir"
  python -m unittest discover -s tests -t .
}

package() {
  cd "$startdir"
  python -m installer --destdir="$pkgdir" dist/*.whl
  install -Dm644 packaging/70-aorus-waterforce.rules "$pkgdir/usr/lib/udev/rules.d/70-aorus-waterforce.rules"
  install -Dm644 packaging/wfctl-sensord.service "$pkgdir/usr/lib/systemd/system/wfctl-sensord.service"
  install -Dm644 packaging/wfctl.tmpfiles "$pkgdir/usr/lib/tmpfiles.d/wfctl.conf"
  install -Dm644 packaging/wfctl-gui.desktop "$pkgdir/usr/share/applications/wfctl-gui.desktop"
  install -Dm644 LICENSE "$pkgdir/usr/share/licenses/wfctl/LICENSE"
  install -Dm644 README.md "$pkgdir/usr/share/doc/wfctl/README.md"
}
