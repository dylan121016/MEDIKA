#!/bin/bash
# Print MEDIKA's Info.plist. Used by build.sh and make-fallback-app.sh.
#   info-plist.sh NAME BUNDLE_ID VERSION MIN_MACOS [fallback]
# Document types are declared with rank Alternate: MEDIKA appears in "Open With" and accepts
# files dropped on its Dock icon, but never becomes the default app for PDFs or pictures.
set -euo pipefail
NAME="$1"; BUNDLE_ID="$2"; VERSION="$3"; MIN_MACOS="$4"; MODE="${5:-native}"

doc_type() { # name, then content types
  local label="$1"; shift
  echo "    <dict>"
  echo "      <key>CFBundleTypeName</key><string>$label</string>"
  echo "      <key>CFBundleTypeRole</key><string>Viewer</string>"
  echo "      <key>LSHandlerRank</key><string>Alternate</string>"
  echo "      <key>LSItemContentTypes</key>"
  echo "      <array>"
  for t in "$@"; do echo "        <string>$t</string>"; done
  echo "      </array>"
  echo "    </dict>"
}

cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleExecutable</key><string>$NAME</string>
  <key>CFBundleIconFile</key><string>MEDIKA</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>$MIN_MACOS</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.healthcare-fitness</string>
  <key>NSHumanReadableCopyright</key><string>Free and open source (MIT).</string>
  <key>NSHighResolutionCapable</key><true/>
EOF

if [ "$MODE" = "native" ]; then
cat <<EOF
  <key>NSPrincipalClass</key><string>NSApplication</string>
  <key>NSSupportsAutomaticTermination</key><false/>
  <key>NSSupportsSuddenTermination</key><false/>
  <key>NSLocalNetworkUsageDescription</key>
  <string>Pair with your iPhone for one encrypted transfer of selected Apple Health readings, paper scans or a visit report.</string>
  <key>NSBonjourServices</key><array><string>_medika-link._tcp</string></array>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key><true/>
  </dict>
  <key>CFBundleDocumentTypes</key>
  <array>
EOF
doc_type "PDF document" com.adobe.pdf
doc_type "Image" public.image
doc_type "Lab table" public.comma-separated-values-text public.tab-separated-values-text
doc_type "Archive" public.zip-archive
doc_type "Health record (XML)" public.xml
doc_type "Health record (JSON)" public.json
doc_type "Medical image" org.nema.dicom
doc_type "Folder" public.folder
cat <<EOF
  </array>
  <key>UTImportedTypeDeclarations</key>
  <array>
    <dict>
      <key>UTTypeIdentifier</key><string>org.nema.dicom</string>
      <key>UTTypeDescription</key><string>DICOM medical image</string>
      <key>UTTypeConformsTo</key><array><string>public.data</string></array>
      <key>UTTypeTagSpecification</key>
      <dict>
        <key>public.filename-extension</key><array><string>dcm</string><string>dicom</string></array>
        <key>public.mime-type</key><array><string>application/dicom</string></array>
      </dict>
    </dict>
  </array>
EOF
fi

cat <<EOF
</dict>
</plist>
EOF
