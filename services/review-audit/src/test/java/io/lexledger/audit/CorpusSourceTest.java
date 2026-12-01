package io.lexledger.audit;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Files;
import java.nio.file.Path;
import org.eclipse.jgit.api.Git;
import org.eclipse.jgit.lib.PersonIdent;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class CorpusSourceTest {

    @TempDir
    Path directory;

    @Test
    void readsTaggedContentEvenAfterTheFileChanges() throws Exception {
        var author = new PersonIdent("test", "test@example.invalid");
        String hash = "a".repeat(64);
        String commit;
        try (Git git = Git.init().setDirectory(directory.toFile()).call()) {
            Path file = Files.createDirectories(directory.resolve("law")).resolve("a.md");
            Files.writeString(file, "first\r\nversion\r\n");
            git.add().addFilepattern("law").call();
            commit = git.commit().setMessage("one").setAuthor(author).setCommitter(author)
                    .setSign(false).call().name();
            git.tag().setName("v1").setAnnotated(true).setMessage("v1").setSigned(false)
                    .setTagger(author).call();
            git.tag().setName("audit-head/3-" + hash).setAnnotated(false).call();
            Files.writeString(file, "second\n");
            git.add().addFilepattern("law").call();
            git.commit().setMessage("two").setAuthor(author).setCommitter(author)
                    .setSign(false).call();
        }
        var keys = SignerTest.keyPair();
        var source = new CorpusSource(SignerTest.properties(keys, keys, directory.toString()));

        assertThat(source.available()).isTrue();
        assertThat(source.commitOfTag("v1")).contains(commit);
        assertThat(source.commitOfTag("missing")).isEmpty();
        assertThat(source.read(commit, "law/a.md")).contains("first\nversion\n");
        assertThat(source.read(commit, "law/none.md")).isEmpty();
        assertThat(source.anchors()).containsExactly(new CorpusSource.Anchor(3, hash));
    }
}
