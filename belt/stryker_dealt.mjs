// The belt's Ignore plugins for StrykerJS. belt/mutants_typescript.py
// starts StrykerJS with this file in its config's `appendPlugins` and one
// of them in `ignorers`; its header says why. Nothing is decided here.
//
// `dealt`, for a weekly shard (#3121), leaves out the mutants dealt to
// another. The config's `dealt` key holds the places of the shard's own
// live mutants, by source file, each spelled as Babel spells a node's
// `loc`. A node that holds none of them is ignored, with everything
// inside it.
//
// `comments`, for a listing (#3154), ignores nothing. At a file's first
// node it logs, as JSON through the logger StrykerJS gives a plugin, the
// file and the line of each of its disable comments. Then it blanks the
// one that the config's `comments` key names for the file, by its index,
// in the parsed file alone: StrykerJS reads its directives from the same
// comments, node by node, after this.
//
// Plain objects: under pnpm this file cannot import StrykerJS's API.

// StrykerJS's own expression for a directive (10.2.0,
// `directive-bookkeeper.ts`), where it disables.
const DISABLE = /^\s?Stryker disable(?: next-line)? [a-zA-Z, ]/u;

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

function comments({ comments: blanked }, logger) {
  return {
    shouldIgnore({ hub, node }) {
      if (node.type === "Program") {
        const { ast, opts } = hub.file;
        const disables = ast.comments.filter(({ value }) =>
          DISABLE.test(value),
        );
        const lines = disables.map(({ loc }) => loc.start.line);
        logger.warn(JSON.stringify({ lines, path: opts.filename }));
        const blank = disables[blanked[opts.filename]];
        if (blank) {
          blank.value = "";
        }
      }
    },
  };
}
comments.inject = ["options", "logger"];

export const strykerPlugins = [
  { kind: "Ignore", name: "dealt", factory: dealt },
  { kind: "Ignore", name: "comments", factory: comments },
];
export const strykerValidationSchema = {
  properties: { comments: { type: "object" }, dealt: { type: "object" } },
};
