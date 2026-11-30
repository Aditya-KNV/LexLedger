package io.lexledger.audit;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.eclipse.jgit.api.Git;
import org.eclipse.jgit.lib.Constants;
import org.eclipse.jgit.lib.ObjectId;
import org.eclipse.jgit.lib.Ref;
import org.eclipse.jgit.lib.Repository;
import org.eclipse.jgit.treewalk.TreeWalk;
import org.springframework.stereotype.Component;

/**
 * Reads the corpus straight from Git, independently of the database. This is what lets a
 * verification catch a database that has been altered.
 */
@Component
class CorpusSource {

    private static final Pattern ANCHOR = Pattern.compile("audit-head/(\\d+)-([0-9a-f]{64})");

    /** A chain head recorded in Git as the tag {@code audit-head/<seq>-<hash>}. */
    record Anchor(long seq, String entryHash) {
    }

    private final String directory;

    CorpusSource(AuditProperties properties) {
        this.directory = properties.corpusRepo();
    }

    boolean available() {
        return directory != null && !directory.isBlank() && new File(directory).isDirectory();
    }

    Optional<String> commitOfTag(String tag) throws IOException {
        try (Git git = Git.open(new File(directory))) {
            ObjectId commit = git.getRepository()
                    .resolve(Constants.R_TAGS + tag + "^{commit}");
            return Optional.ofNullable(commit).map(ObjectId::name);
        }
    }

    /** The file's text at a commit, with line endings normalised as at ingestion. */
    Optional<String> read(String commit, String path) throws IOException {
        try (Git git = Git.open(new File(directory))) {
            Repository repository = git.getRepository();
            ObjectId id = repository.resolve(commit + "^{commit}");
            if (id == null) {
                return Optional.empty();
            }
            var tree = repository.parseCommit(id).getTree();
            try (TreeWalk walk = TreeWalk.forPath(repository, path, tree)) {
                if (walk == null) {
                    return Optional.empty();
                }
                byte[] bytes = repository.open(walk.getObjectId(0)).getBytes();
                return Optional.of(
                        new String(bytes, StandardCharsets.UTF_8).replace("\r\n", "\n"));
            }
        }
    }

    List<Anchor> anchors() throws IOException {
        List<Anchor> anchors = new ArrayList<>();
        try (Git git = Git.open(new File(directory))) {
            for (Ref ref : git.getRepository().getRefDatabase()
                    .getRefsByPrefix(Constants.R_TAGS + "audit-head/")) {
                Matcher matcher = ANCHOR.matcher(ref.getName().substring(Constants.R_TAGS.length()));
                if (matcher.matches()) {
                    anchors.add(new Anchor(Long.parseLong(matcher.group(1)), matcher.group(2)));
                }
            }
        }
        return anchors;
    }
}
