// Parse only our documented, fixed-origin provenance format. A contributor's
// arbitrary source.reference must never turn into an executable/external URL.
export function testKitProvenance(reference){
  if(typeof reference!=="string")return null;
  const match=/^Harnessary kit ([a-zA-Z0-9.-]{1,32}); bundle-sha256=([a-f0-9]{64}); source-set=([a-f0-9]{64}); audit=https:\/\/harnessary\.com\/test-kit\/releases\/\3\/manifest\.json$/.exec(reference);
  if(!match)return null;
  const [,version,bundleSha256,sourceSetId]=match;
  return {version,bundleSha256,sourceSetId,manifestUrl:`/test-kit/releases/${sourceSetId}/manifest.json`,downloadUrl:`/test-kit/harnessary-test-kit-${bundleSha256}.pyz`};
}
