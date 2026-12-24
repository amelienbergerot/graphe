"""What the Kotlin reader (graphe/kotlin.py, T-0141) knows of the libraries outside a host: the declarations its types
pass through most, written in Kotlin and read as a host's files are. They give no node: a call to one is `external`,
its result and its lambda's receiver known (`client.apply { .. }`, `list.map { it.f() }`, `runBlocking { .. }`).
A name absent here is only an unknown type, never a wrong one.
shortcut: a hand-kept list, the signatures simplified (no `inline`, no `vararg`'s overloads); to extend when a host's
sends on a library's result are left to the name."""

LIBRARY = """\
package kotlin

open class Any {
    fun equals(other: Any): Boolean
    fun hashCode(): Int
    fun toString(): String
}
object Unit
class Nothing
open class Number : Comparable<Number> {
    fun toInt(): Int
    fun toLong(): Long
    fun toDouble(): Double
    fun toByte(): Byte
    fun toShort(): Short
    fun toFloat(): Float
    fun toChar(): Char
}
class Int : Number()
class Long : Number()
class Short : Number()
class Byte : Number()
class Double : Number()
class Float : Number()
class UInt : Comparable<UInt>
class ULong : Comparable<ULong>
class UByte : Comparable<UByte>
class UShort : Comparable<UShort>
class Boolean : Comparable<Boolean>
class Char : Comparable<Char>
interface CharSequence {
    val length: Int
    fun get(index: Int): Char
    fun subSequence(start: Int, end: Int): CharSequence
}
class String : CharSequence, Comparable<String>
interface Comparable<in T> {
    fun compareTo(other: T): Int
}
class Array<T>(size: Int, init: (Int) -> T) {
    val size: Int
    fun get(index: Int): T
}
class ByteArray {
    val size: Int
    fun get(index: Int): Byte
}
class IntArray {
    val size: Int
    fun get(index: Int): Int
}
class LongArray {
    val size: Int
    fun get(index: Int): Long
}
class CharArray {
    val size: Int
    fun get(index: Int): Char
}
class BooleanArray
class ShortArray
class FloatArray
class DoubleArray
data class Pair<A, B>(val first: A, val second: B)
data class Triple<A, B, C>(val first: A, val second: B, val third: C)
interface Lazy<out T> {
    val value: T
}
class Result<out T> {
    fun getOrNull(): T
    fun getOrThrow(): T
    fun exceptionOrNull(): Throwable
    val isSuccess: Boolean
    val isFailure: Boolean
}
open class Throwable {
    val message: String
    val cause: Throwable
    fun printStackTrace()
    fun addSuppressed(other: Throwable)
}
open class Exception : Throwable()
open class RuntimeException : Exception()
open class IllegalArgumentException : RuntimeException()
open class IllegalStateException : RuntimeException()
open class UnsupportedOperationException : RuntimeException()
open class Error : Throwable()
interface Annotation
interface AutoCloseable {
    fun close()
}
fun <T, R> T.let(block: (T) -> R): R
fun <T, R> T.run(block: T.() -> R): R
fun <T> T.apply(block: T.() -> Unit): T
fun <T> T.also(block: (T) -> Unit): T
fun <T> T.takeIf(predicate: (T) -> Boolean): T
fun <T> T.takeUnless(predicate: (T) -> Boolean): T
fun <R> run(block: () -> R): R
fun <T, R> with(receiver: T, block: T.() -> R): R
fun <T, R> T.use(block: (T) -> R): R
fun <T> lazy(initializer: () -> T): Lazy<T>
fun <T> lazy(mode: LazyThreadSafetyMode, initializer: () -> T): Lazy<T>
fun <T> lazyOf(value: T): Lazy<T>
fun <R> runCatching(block: () -> R): Result<R>
fun <T, R> T.runCatching(block: T.() -> R): Result<R>
fun <T> Result<T>.onSuccess(action: (T) -> Unit): Result<T>
fun <T> Result<T>.onFailure(action: (Throwable) -> Unit): Result<T>
fun <T> Result<T>.getOrElse(onFailure: (Throwable) -> T): T
fun <T> Result<T>.getOrDefault(value: T): T
fun <T, R> Result<T>.map(transform: (T) -> R): Result<R>
fun <T, R> Result<T>.fold(onSuccess: (T) -> R, onFailure: (Throwable) -> R): R
fun <A, B> A.to(other: B): Pair<A, B>
fun repeat(times: Int, action: (Int) -> Unit)
fun <T> synchronized(lock: Any, block: () -> T): T
fun <T> requireNotNull(value: T, message: () -> Any = {}): T
fun <T> checkNotNull(value: T, message: () -> Any = {}): T
fun require(value: Boolean, message: () -> Any = {})
fun check(value: Boolean, message: () -> Any = {})
fun error(message: Any): Nothing
fun <T> arrayOf(vararg elements: T): Array<T>
fun <T> arrayOfNulls(size: Int): Array<T>
fun byteArrayOf(vararg elements: Byte): ByteArray
fun intArrayOf(vararg elements: Int): IntArray
fun Any.toString(): String
fun Any.hashCode(): Int
fun Throwable.stackTraceToString(): String

package kotlin.io

fun println(message: Any = "")
fun print(message: Any)
fun <T, R> T.use(block: (T) -> R): R

package kotlin.collections

interface Iterator<out T> {
    fun next(): T
    fun hasNext(): Boolean
}
interface MutableIterator<out T> : Iterator<T> {
    fun remove()
}
interface Iterable<out T> {
    fun iterator(): Iterator<T>
}
interface Collection<out E> : Iterable<E> {
    val size: Int
    fun isEmpty(): Boolean
    fun contains(element: E): Boolean
    fun containsAll(elements: Collection<E>): Boolean
}
interface MutableCollection<E> : Collection<E> {
    fun add(element: E): Boolean
    fun remove(element: E): Boolean
    fun addAll(elements: Collection<E>): Boolean
    fun removeAll(elements: Collection<E>): Boolean
    fun retainAll(elements: Collection<E>): Boolean
    fun clear()
}
interface List<out E> : Collection<E> {
    fun get(index: Int): E
    fun indexOf(element: E): Int
    fun lastIndexOf(element: E): Int
    fun subList(from: Int, to: Int): List<E>
}
interface MutableList<E> : List<E>, MutableCollection<E> {
    fun set(index: Int, element: E): E
    fun removeAt(index: Int): E
}
class ArrayList<E> : MutableList<E>
class ArrayDeque<E> : MutableList<E> {
    fun addLast(element: E)
    fun addFirst(element: E)
    fun removeFirst(): E
    fun removeLast(): E
}
interface Set<out E> : Collection<E>
interface MutableSet<E> : Set<E>, MutableCollection<E>
class HashSet<E> : MutableSet<E>
class LinkedHashSet<E> : MutableSet<E>
interface Map<K, out V> {
    val size: Int
    val keys: Set<K>
    val values: Collection<V>
    val entries: Set<Map.Entry<K, V>>
    fun get(key: K): V
    fun containsKey(key: K): Boolean
    fun containsValue(value: V): Boolean
    fun isEmpty(): Boolean
    interface Entry<out K, out V> {
        val key: K
        val value: V
    }
}
interface MutableMap<K, V> : Map<K, V> {
    fun put(key: K, value: V): V
    fun remove(key: K): V
    fun putAll(from: Map<K, V>)
    fun clear()
}
class HashMap<K, V> : MutableMap<K, V>
class LinkedHashMap<K, V> : MutableMap<K, V>
class IndexedValue<out T>(val index: Int, val value: T)
fun <T> List(size: Int, init: (Int) -> T): List<T>
fun <T> MutableList(size: Int, init: (Int) -> T): MutableList<T>
fun <T> listOf(vararg elements: T): List<T>
fun <T> listOfNotNull(vararg elements: T): List<T>
fun <T> emptyList(): List<T>
fun <T> mutableListOf(vararg elements: T): MutableList<T>
fun <T> arrayListOf(vararg elements: T): ArrayList<T>
fun <T> buildList(block: MutableList<T>.() -> Unit): List<T>
fun <T> setOf(vararg elements: T): Set<T>
fun <T> emptySet(): Set<T>
fun <T> mutableSetOf(vararg elements: T): MutableSet<T>
fun <T> hashSetOf(vararg elements: T): HashSet<T>
fun <T> buildSet(block: MutableSet<T>.() -> Unit): Set<T>
fun <K, V> mapOf(vararg pairs: Pair<K, V>): Map<K, V>
fun <K, V> emptyMap(): Map<K, V>
fun <K, V> mutableMapOf(vararg pairs: Pair<K, V>): MutableMap<K, V>
fun <K, V> hashMapOf(vararg pairs: Pair<K, V>): HashMap<K, V>
fun <K, V> buildMap(block: MutableMap<K, V>.() -> Unit): Map<K, V>
fun <T, R> Iterable<T>.map(transform: (T) -> R): List<R>
fun <T, R> Iterable<T>.mapNotNull(transform: (T) -> R): List<R>
fun <T, R> Iterable<T>.mapIndexed(transform: (Int, T) -> R): List<R>
fun <T, R> Iterable<T>.flatMap(transform: (T) -> Iterable<R>): List<R>
fun <T> Iterable<Iterable<T>>.flatten(): List<T>
fun <T> Iterable<T>.filter(predicate: (T) -> Boolean): List<T>
fun <T> Iterable<T>.filterNot(predicate: (T) -> Boolean): List<T>
fun <T> Iterable<T>.filterNotNull(): List<T>
fun <R> Iterable<Any>.filterIsInstance(): List<R>
fun <T> Iterable<T>.forEach(action: (T) -> Unit)
fun <T> Iterable<T>.forEachIndexed(action: (Int, T) -> Unit)
fun <T> Iterable<T>.onEach(action: (T) -> Unit): Iterable<T>
fun <T> Iterable<T>.first(predicate: (T) -> Boolean = {}): T
fun <T> Iterable<T>.firstOrNull(predicate: (T) -> Boolean = {}): T
fun <T> Iterable<T>.last(predicate: (T) -> Boolean = {}): T
fun <T> Iterable<T>.lastOrNull(predicate: (T) -> Boolean = {}): T
fun <T> Iterable<T>.single(predicate: (T) -> Boolean = {}): T
fun <T> Iterable<T>.singleOrNull(predicate: (T) -> Boolean = {}): T
fun <T> Iterable<T>.find(predicate: (T) -> Boolean): T
fun <T> Iterable<T>.findLast(predicate: (T) -> Boolean): T
fun <T> Iterable<T>.any(predicate: (T) -> Boolean = {}): Boolean
fun <T> Iterable<T>.all(predicate: (T) -> Boolean): Boolean
fun <T> Iterable<T>.none(predicate: (T) -> Boolean = {}): Boolean
fun <T> Iterable<T>.count(predicate: (T) -> Boolean = {}): Int
fun <T> Iterable<T>.toList(): List<T>
fun <T> Iterable<T>.toMutableList(): MutableList<T>
fun <T> Iterable<T>.toSet(): Set<T>
fun <T> Iterable<T>.toMutableSet(): MutableSet<T>
fun <T> Iterable<T>.sorted(): List<T>
fun <T> Iterable<T>.sortedBy(selector: (T) -> Any): List<T>
fun <T> Iterable<T>.sortedByDescending(selector: (T) -> Any): List<T>
fun <T> Iterable<T>.sortedWith(comparator: Any): List<T>
fun <T> Iterable<T>.reversed(): List<T>
fun <T> Iterable<T>.distinct(): List<T>
fun <T> Iterable<T>.distinctBy(selector: (T) -> Any): List<T>
fun <T> Iterable<T>.drop(n: Int): List<T>
fun <T> Iterable<T>.take(n: Int): List<T>
fun <T> Iterable<T>.dropWhile(predicate: (T) -> Boolean): List<T>
fun <T> Iterable<T>.takeWhile(predicate: (T) -> Boolean): List<T>
fun <T> Iterable<T>.minByOrNull(selector: (T) -> Any): T
fun <T> Iterable<T>.maxByOrNull(selector: (T) -> Any): T
fun <T> Iterable<T>.minBy(selector: (T) -> Any): T
fun <T> Iterable<T>.maxBy(selector: (T) -> Any): T
fun <T> Iterable<T>.maxOrNull(): T
fun <T> Iterable<T>.minOrNull(): T
fun <T> Iterable<T>.partition(predicate: (T) -> Boolean): Pair<List<T>, List<T>>
fun <T, K> Iterable<T>.groupBy(selector: (T) -> K): Map<K, List<T>>
fun <T, K> Iterable<T>.associateBy(selector: (T) -> K): Map<K, T>
fun <T, V> Iterable<T>.associateWith(selector: (T) -> V): Map<T, V>
fun <T, K, V> Iterable<T>.associate(transform: (T) -> Pair<K, V>): Map<K, V>
fun <T, R> Iterable<T>.zip(other: Iterable<R>): List<Pair<T, R>>
fun <T, R> Iterable<T>.fold(initial: R, operation: (R, T) -> R): R
fun <T> Iterable<T>.reduce(operation: (T, T) -> T): T
fun <T> Iterable<T>.joinToString(separator: CharSequence = "", prefix: CharSequence = "", postfix: CharSequence = "", limit: Int = 0, truncated: CharSequence = "", transform: (T) -> CharSequence = {}): String
fun <T> Iterable<T>.withIndex(): Iterable<IndexedValue<T>>
fun <T> Iterable<T>.asSequence(): Sequence<T>
fun <T> Iterable<T>.contains(element: T): Boolean
fun <T> Iterable<T>.elementAt(index: Int): T
fun <T> Iterable<T>.sumOf(selector: (T) -> Int): Int
fun <K, V> Iterable<Pair<K, V>>.toMap(): Map<K, V>
fun <T> Iterable<T>.chunked(size: Int): List<List<T>>
fun <T> Collection<T>.isNotEmpty(): Boolean
fun <T> Collection<T>.isNullOrEmpty(): Boolean
fun <T> Collection<T>.orEmpty(): Collection<T>
fun <T> List<T>.orEmpty(): List<T>
fun <T> List<T>.getOrNull(index: Int): T
fun <T> List<T>.getOrElse(index: Int, value: (Int) -> T): T
fun <T> List<T>.asReversed(): List<T>
fun <T> MutableList<T>.removeFirst(): T
fun <T> MutableList<T>.removeLast(): T
fun <T> MutableList<T>.removeFirstOrNull(): T
fun <T> MutableList<T>.removeLastOrNull(): T
fun <T> MutableCollection<T>.removeAll(predicate: (T) -> Boolean): Boolean
fun <K, V> Map<K, V>.isNotEmpty(): Boolean
fun <K, V> Map<K, V>.orEmpty(): Map<K, V>
fun <K, V> Map<K, V>.getValue(key: K): V
fun <K, V> Map<K, V>.getOrElse(key: K, value: () -> V): V
fun <K, V> Map<K, V>.getOrDefault(key: K, value: V): V
fun <K, V> Map<K, V>.forEach(action: (Map.Entry<K, V>) -> Unit)
fun <K, V, R> Map<K, V>.map(transform: (Map.Entry<K, V>) -> R): List<R>
fun <K, V> Map<K, V>.filter(predicate: (Map.Entry<K, V>) -> Boolean): Map<K, V>
fun <K, V> Map<K, V>.filterKeys(predicate: (K) -> Boolean): Map<K, V>
fun <K, V> Map<K, V>.filterValues(predicate: (V) -> Boolean): Map<K, V>
fun <K, V, R> Map<K, V>.mapValues(transform: (Map.Entry<K, V>) -> R): Map<K, R>
fun <K, V, R> Map<K, V>.mapKeys(transform: (Map.Entry<K, V>) -> R): Map<R, V>
fun <K, V> Map<K, V>.any(predicate: (Map.Entry<K, V>) -> Boolean): Boolean
fun <K, V> Map<K, V>.all(predicate: (Map.Entry<K, V>) -> Boolean): Boolean
fun <K, V> Map<K, V>.toMap(): Map<K, V>
fun <K, V> Map<K, V>.toMutableMap(): MutableMap<K, V>
fun <K, V> Map<K, V>.toList(): List<Pair<K, V>>
fun <K, V> MutableMap<K, V>.getOrPut(key: K, value: () -> V): V
fun <K, V> Map.Entry<K, V>.component1(): K
fun <K, V> Map.Entry<K, V>.component2(): V
fun <T, R> Array<T>.map(transform: (T) -> R): List<R>
fun <T> Array<T>.filter(predicate: (T) -> Boolean): List<T>
fun <T> Array<T>.forEach(action: (T) -> Unit)
fun <T> Array<T>.first(): T
fun <T> Array<T>.firstOrNull(predicate: (T) -> Boolean = {}): T
fun <T> Array<T>.find(predicate: (T) -> Boolean): T
fun <T> Array<T>.toList(): List<T>
fun <T> Array<T>.toSet(): Set<T>
fun <T> Array<T>.asList(): List<T>
fun ByteArray.copyOf(size: Int = 0): ByteArray
fun ByteArray.copyOfRange(from: Int, to: Int): ByteArray
fun ByteArray.contentEquals(other: ByteArray): Boolean
fun ByteArray.contentHashCode(): Int

package kotlin.sequences

interface Sequence<out T> {
    fun iterator(): Iterator<T>
}
class SequenceScope<in T> {
    fun yield(value: T)
    fun yieldAll(values: Any)
}
fun <T> sequence(block: suspend SequenceScope<T>.() -> Unit): Sequence<T>
fun <T> sequenceOf(vararg elements: T): Sequence<T>
fun <T> generateSequence(seed: T, next: (T) -> T): Sequence<T>
fun <T, R> Sequence<T>.map(transform: (T) -> R): Sequence<R>
fun <T, R> Sequence<T>.mapNotNull(transform: (T) -> R): Sequence<R>
fun <T, R> Sequence<T>.flatMap(transform: (T) -> Any): Sequence<R>
fun <T> Sequence<T>.filter(predicate: (T) -> Boolean): Sequence<T>
fun <T> Sequence<T>.filterNot(predicate: (T) -> Boolean): Sequence<T>
fun <T> Sequence<T>.filterNotNull(): Sequence<T>
fun <R> Sequence<Any>.filterIsInstance(): Sequence<R>
fun <T> Sequence<T>.forEach(action: (T) -> Unit)
fun <T> Sequence<T>.first(predicate: (T) -> Boolean = {}): T
fun <T> Sequence<T>.firstOrNull(predicate: (T) -> Boolean = {}): T
fun <T> Sequence<T>.last(): T
fun <T> Sequence<T>.find(predicate: (T) -> Boolean): T
fun <T> Sequence<T>.any(predicate: (T) -> Boolean = {}): Boolean
fun <T> Sequence<T>.all(predicate: (T) -> Boolean): Boolean
fun <T> Sequence<T>.toList(): List<T>
fun <T> Sequence<T>.toSet(): Set<T>
fun <T> Sequence<T>.drop(n: Int): Sequence<T>
fun <T> Sequence<T>.take(n: Int): Sequence<T>
fun <T> Sequence<T>.takeWhile(predicate: (T) -> Boolean): Sequence<T>
fun <T> Sequence<T>.joinToString(separator: CharSequence = "", prefix: CharSequence = "", postfix: CharSequence = "", limit: Int = 0, truncated: CharSequence = "", transform: (T) -> CharSequence = {}): String

package kotlin.text

class StringBuilder : CharSequence {
    fun append(value: Any): StringBuilder
    fun insert(index: Int, value: Any): StringBuilder
    fun delete(start: Int, end: Int): StringBuilder
    fun deleteAt(index: Int): StringBuilder
    fun deleteCharAt(index: Int): StringBuilder
    fun deleteRange(start: Int, end: Int): StringBuilder
    fun replace(start: Int, end: Int, value: String): StringBuilder
    fun reverse(): StringBuilder
    fun indexOf(value: String, start: Int = 0): Int
    fun lastIndexOf(value: String, start: Int = 0): Int
    fun capacity(): Int
    fun setLength(length: Int)
    fun clear(): StringBuilder
}
class Regex(pattern: String) {
    fun matches(input: CharSequence): Boolean
    fun find(input: CharSequence, start: Int = 0): MatchResult
    fun findAll(input: CharSequence): Sequence<MatchResult>
    fun matchEntire(input: CharSequence): MatchResult
    fun replace(input: CharSequence, replacement: Any): String
    fun containsMatchIn(input: CharSequence): Boolean
}
interface MatchResult {
    val value: String
    val groupValues: List<String>
}
class Charset
fun buildString(block: StringBuilder.() -> Unit): String
fun buildString(capacity: Int, block: StringBuilder.() -> Unit): String
fun StringBuilder.appendLine(value: Any = ""): StringBuilder
fun String.trim(): String
fun String.trimIndent(): String
fun String.trimMargin(prefix: String = ""): String
fun String.trimStart(vararg chars: Char): String
fun String.trimEnd(vararg chars: Char): String
fun String.lowercase(): String
fun String.uppercase(): String
fun String.toByteArray(charset: Charset = 0): ByteArray
fun String.encodeToByteArray(): ByteArray
fun ByteArray.decodeToString(start: Int = 0, end: Int = 0): String
fun String.substring(start: Int, end: Int = 0): String
fun String.substringBefore(delimiter: Any, missing: String = ""): String
fun String.substringAfter(delimiter: Any, missing: String = ""): String
fun String.substringBeforeLast(delimiter: Any, missing: String = ""): String
fun String.substringAfterLast(delimiter: Any, missing: String = ""): String
fun String.removePrefix(prefix: CharSequence): String
fun String.removeSuffix(suffix: CharSequence): String
fun String.replace(old: Any, new: Any, ignoreCase: Boolean = false): String
fun String.padStart(length: Int, char: Char = 0): String
fun String.padEnd(length: Int, char: Char = 0): String
fun CharSequence.repeat(n: Int): String
fun CharSequence.split(vararg delimiters: Any, ignoreCase: Boolean = false, limit: Int = 0): List<String>
fun CharSequence.splitToSequence(vararg delimiters: Any, ignoreCase: Boolean = false, limit: Int = 0): Sequence<String>
fun CharSequence.lines(): List<String>
fun CharSequence.lineSequence(): Sequence<String>
fun CharSequence.isEmpty(): Boolean
fun CharSequence.isNotEmpty(): Boolean
fun CharSequence.isBlank(): Boolean
fun CharSequence.isNotBlank(): Boolean
fun CharSequence.isNullOrEmpty(): Boolean
fun CharSequence.isNullOrBlank(): Boolean
fun CharSequence.startsWith(prefix: Any, ignoreCase: Boolean = false): Boolean
fun CharSequence.endsWith(suffix: Any, ignoreCase: Boolean = false): Boolean
fun CharSequence.contains(other: Any, ignoreCase: Boolean = false): Boolean
fun CharSequence.indexOf(other: Any, start: Int = 0, ignoreCase: Boolean = false): Int
fun CharSequence.lastIndexOf(other: Any, start: Int = 0, ignoreCase: Boolean = false): Int
fun CharSequence.forEach(action: (Char) -> Unit)
fun <R> CharSequence.map(transform: (Char) -> R): List<R>
fun CharSequence.filter(predicate: (Char) -> Boolean): String
fun CharSequence.first(): Char
fun CharSequence.last(): Char
fun String.orEmpty(): String
fun String.toInt(radix: Int = 0): Int
fun String.toIntOrNull(radix: Int = 0): Int
fun String.toLong(radix: Int = 0): Long
fun String.toLongOrNull(radix: Int = 0): Long
fun String.toBoolean(): Boolean
fun String.toRegex(): Regex
fun String.format(vararg arguments: Any): String
fun String.equals(other: String, ignoreCase: Boolean = false): Boolean

package kotlinx.coroutines

interface CoroutineScope {
    val coroutineContext: CoroutineContext
}
interface Job : CoroutineContext {
    val isActive: Boolean
    val isCompleted: Boolean
    val isCancelled: Boolean
    fun cancel(cause: Throwable = 0)
    fun join()
    fun start(): Boolean
}
interface Deferred<out T> : Job {
    fun await(): T
}
interface CompletableDeferred<T> : Deferred<T> {
    fun complete(value: T): Boolean
    fun completeExceptionally(cause: Throwable): Boolean
}
fun <T> runBlocking(context: Any = 0, block: suspend CoroutineScope.() -> T): T
fun <T> withContext(context: Any, block: suspend CoroutineScope.() -> T): T
fun <T> coroutineScope(block: suspend CoroutineScope.() -> T): T
fun <T> supervisorScope(block: suspend CoroutineScope.() -> T): T
fun <T> withTimeout(time: Any, block: suspend CoroutineScope.() -> T): T
fun <T> withTimeoutOrNull(time: Any, block: suspend CoroutineScope.() -> T): T
fun CoroutineScope.launch(context: Any = 0, start: Any = 0, block: suspend CoroutineScope.() -> Unit): Job
fun <T> CoroutineScope.async(context: Any = 0, start: Any = 0, block: suspend CoroutineScope.() -> T): Deferred<T>
fun delay(time: Any)
fun <T> Collection<Deferred<T>>.awaitAll(): List<T>

package kotlinx.coroutines.test

interface TestScope : kotlinx.coroutines.CoroutineScope
fun runTest(context: Any = 0, timeout: Any = 0, testBody: suspend TestScope.() -> Unit)

package kotlin.test

fun <T> assertFailsWith(message: Any = "", block: () -> Unit): T
fun <T> assertFailsWith(type: Any, message: Any, block: () -> Unit): T
fun assertFails(message: Any = "", block: () -> Unit): Throwable

package kotlin.coroutines

interface CoroutineContext
"""
