// StrykerJS's Ignore plugin for a weekly shard (#3121): leaves out the
// mutants dealt to another. belt/mutants_typescript.py deals, and starts
// StrykerJS with this in its config's `appendPlugins`; its header says
// why. Nothing is decided here.
//
// The config's `dealt` key holds the places of the shard's own live
// mutants, by source file, each spelled as Babel spells a node's `loc`. A
// node that holds none of them is ignored, with everything inside it.
//
// A plain object: under pnpm this file cannot import StrykerJS's API.
function isInOrder(from, to) {
  return (
    from.line < to.line || (from.line === to.line && from.column <= to.column)
  );
}

function isHolding(node, place) {
  return isInOrder(node.start, place.start) && isInOrder(place.end, node.end);
}

function dealt({ dealt: live }) {
  return {
    shouldIgnore({ hub, node }) {
      const places = live[hub.file.opts.filename] ?? [];
      return places.some((place) => isHolding(node.loc, place))
        ? undefined
        : "dealt to another shard";
    },
  };
}
dealt.inject = ["options"];

export const strykerPlugins = [
  { kind: "Ignore", name: "dealt", factory: dealt },
];
export const strykerValidationSchema = {
  properties: { dealt: { type: "object" } },
};
